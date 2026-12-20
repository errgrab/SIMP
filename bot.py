import time
from discord.ext import tasks, commands
from settings import option, reminder
from economy import current, settle
from config import RENT, REPORT_CHANNEL, EXCLUDED
import json
import logging

import discord

from db import Database
from models import User, VoiceSession, Message, Mention
from config import GUILD_ID
from debug_cog import DebugCog
from admin import Admin

log = logging.getLogger(__name__)

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
intents.members = True

bot = commands.Bot(
    command_prefix="!",
    intents=intents,
    allowed_mentions=discord.AllowedMentions.none(),
)
db = Database("simp.db")
conn = db.connection
bot.add_cog(DebugCog(bot, db))
bot.add_cog(Admin(conn))

_open_voice_sessions: dict[int, VoiceSession] = {}


def word_repeat_count(content: str) -> int:
    words = content.strip().lower().split()
    seen = set()
    repeated = 0
    for w in words:
        if w in seen:
            repeated += 1
        else:
            seen.add(w)
    return repeated


async def reconcile_voice_sessions() -> None:
    now = int(discord.utils.utcnow().timestamp())
    connected: dict[int, discord.VoiceChannel] = {}
    guild = bot.get_guild(GUILD_ID)
    if guild is None:
        log.warning("Guild %s unavailable", GUILD_ID)
        return

    for vc in guild.voice_channels:
        if vc.id in EXCLUDED:
            continue
        for member in vc.members:
            if not member.bot:
                connected[member.id] = vc

    for session in VoiceSession.open_sessions(db):
        still_here = connected.get(session.user_id)
        cached = guild.get_member(session.user_id)
        username = cached.display_name if cached else str(session.user_id)

        if still_here and still_here.id == session.channel_id:
            _open_voice_sessions[session.user_id] = session
            connected.pop(session.user_id, None)
            log.info(
                "Voice resumed: [%s] %s on %s",
                session.id,
                username,
                still_here.name,
            )
        else:
            session.end(db, left_at=now)
            log.info(
                "Voice closed: [%s] %s (left_at approximated)",
                session.id,
                username,
            )

    for user_id, vc in connected.items():
        current = vc.guild.get_member(user_id)
        if current is None:
            continue
        User.upsert(db, id=user_id, nickname=current.display_name)
        session = VoiceSession.start(
            db, user_id=user_id, channel_id=vc.id, joined_at=now
        )
        _open_voice_sessions[user_id] = session
        log.info(
            "Voice session started on reconnect: %s on %s",
            current.display_name,
            vc.name,
        )


def close_all_voice_sessions() -> None:
    now = int(discord.utils.utcnow().timestamp())

    for user_id, session in list(_open_voice_sessions.items()):
        session.end(db, left_at=now)
        log.info(
            "Voice closed on shutdown: [%s] user %s",
            session.id,
            user_id,
        )
    _open_voice_sessions.clear()

    # segurança: se por algum motivo houver linhas abertas que o dict
    # local não tem (ex: bug, race condition), fecha elas também
    for session in VoiceSession.open_sessions(db):
        session.end(db, left_at=now)
        log.info(
            "Voice closed on shutdown (orphan): [%s]",
            session.id,
        )


async def sync_guild_members() -> None:
    guild = bot.get_guild(GUILD_ID)
    if guild is None:
        log.warning("Guild %s unavailable", GUILD_ID)
        return
    members = [
        {"id": m.id, "nickname": m.display_name}
        async for m in guild.fetch_members(limit=None)
        if not m.bot
    ]
    db.sync_users(members=json.dumps(members))
    log.info(
        "Synced %s members in %s",
        len(members),
        guild.name,
    )


@bot.event
async def on_ready() -> None:
    log.info(
        "Bot logged in as: %s",
        bot.user,
    )
    for old in VoiceSession.open_sessions(db):
        row = conn.execute(
            "SELECT seen FROM heartbeat WHERE uid=?", (old.user_id,)
        ).fetchone()
        old.end(db, max(old.joined_at, row[0] if row else old.joined_at))
    _open_voice_sessions.clear()
    await sync_guild_members()
    if not clock.is_running():
        clock.start()
    await reconcile_voice_sessions()


@bot.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot or not message.guild or message.guild.id != GUILD_ID:
        return

    if message.content.startswith("!"):
        await bot.process_commands(message)
        return
    if message.channel.id in EXCLUDED:
        return
    User.upsert(db, id=message.author.id, nickname=message.author.display_name)
    content = message.content
    words = content.split()
    repeats = word_repeat_count(content)

    Message.log(
        db,
        user_id=message.author.id,
        channel_id=message.channel.id,
        message_id=message.id,
        chars=len(content),
        words=len(words),
        repeated_words=repeats,
    )

    log.info(
        "Message logged: %s: chars: %s, words: %s, repeated: %s",
        message.author.display_name,
        len(content),
        len(words),
        repeats,
    )

    targets = {
        m.id: m
        for m in message.mentions
        if not m.bot and m.id != message.author.id
    }

    ref = message.reference
    if ref and isinstance(ref.resolved, discord.Message):
        author = ref.resolved.author
        if not author.bot and author.id != message.author.id:
            targets[author.id] = author

    media = ",".join(
        (a.content_type or "file").split("/")[0] for a in message.attachments
    )
    with conn:
        conn.execute(
            """INSERT OR IGNORE INTO details(mid,media,reply)
          VALUES(?,?,?)""",
            (message.id, media, ref.message_id if ref else None),
        )
        if "image" in media:
            conn.execute(
                "UPDATE log_message SET image=1 WHERE message_id=?",
                (message.id,),
            )
    for member in targets.values():
        User.upsert(db, id=member.id, nickname=member.display_name)
        Mention.log(
            db,
            user_id=message.author.id,
            channel_id=message.channel.id,
            message_id=message.id,
            target_id=member.id,
        )
        log.info(
            "Mention logged: %s -> %s",
            message.author.display_name,
            member.display_name,
        )


@bot.event
async def on_voice_state_update(
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
) -> None:
    if member.bot or member.guild.id != GUILD_ID:
        return

    now = int(discord.utils.utcnow().timestamp())

    if before.channel is not None and before.channel != after.channel:
        session = _open_voice_sessions.pop(member.id, None)
        if session:
            session.end(db, left_at=now)
            log.info(
                "Voice logged: ending %s on %s",
                member.display_name,
                before.channel.name,
            )

    if (
        after.channel is not None
        and after.channel.id not in EXCLUDED
        and before.channel != after.channel
    ):
        User.upsert(db, id=member.id, nickname=member.display_name)
        session = VoiceSession.start(
            db, user_id=member.id, channel_id=after.channel.id, joined_at=now
        )
        _open_voice_sessions[member.id] = session
        log.info(
            "Voice logged: starting %s on %s",
            member.display_name,
            after.channel.name,
        )


@tasks.loop(seconds=60)
async def clock() -> None:
    try:
        await tick()
    except Exception:
        log.exception("Cycle or voice update failed")


async def tick() -> None:
    guild = bot.get_guild(GUILD_ID)
    if not guild or not bot.is_ready():
        return
    now = int(time.time())
    with conn:
        for vc in guild.voice_channels:
            people = [m for m in vc.members if not m.bot]
            for m in people:
                conn.execute("REPLACE INTO heartbeat VALUES(?,?)", (m.id, now))
                if vc.id in EXCLUDED:
                    continue
                state = (
                    "afk"
                    if vc == guild.afk_channel
                    else ("social" if len(people) > 1 else "solo")
                )
                conn.execute(
                    "INSERT OR IGNORE INTO minutes VALUES(?,?,?,?)",
                    (now - now % 60, m.id, vc.id, state),
                )
    settle(conn, now - now % 60, option(conn, "aluguel", RENT))
    channel = guild.get_channel(option(conn, "canal", REPORT_CHANNEL))
    if isinstance(channel, discord.TextChannel):
        ping = bool(option(conn, "ping"))
        prefix = "@everyone " if ping else ""
        mentions = discord.AllowedMentions(
            everyone=ping, users=False, roles=False
        )
        notice = reminder(conn, now)
        if notice:
            await channel.send(prefix + notice[1], allowed_mentions=mentions)
            with conn:
                conn.execute(
                    "INSERT OR IGNORE INTO reminders VALUES(?)", (notice[0],)
                )
        pending = conn.execute("""SELECT start,report,finish FROM cycles
            WHERE sent=0 AND report IS NOT NULL ORDER BY start""").fetchall()
        for start, report, finish in pending:
            names = [
                f"<@{uid}>"
                for uid, in conn.execute(
                    "SELECT uid FROM penalties WHERE start=? ORDER BY uid",
                    (start,),
                )
                if option(conn, "punicao") and guild.get_member(uid)
            ]
            tag = prefix if now - finish < 120 else ""
            await channel.send(tag + report, allowed_mentions=mentions)
            for i in range(0, len(names), 70):
                await channel.send(
                    "Saldo zerado ou negativo • "
                    + " ".join(names[i:i + 70]),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            with conn:
                conn.execute(
                    "UPDATE cycles SET sent=1 WHERE start=?", (start,)
                )


@bot.event
async def on_raw_message_delete(
    payload: discord.RawMessageDeleteEvent,
) -> None:
    if payload.guild_id == GUILD_ID:
        with conn:
            conn.execute(
                "UPDATE details SET deleted=1 WHERE mid=?",
                (payload.message_id,),
            )


@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent) -> None:
    if (
        payload.guild_id == GUILD_ID
        and payload.member
        and not payload.member.bot
    ):
        with conn:
            conn.execute(
                """INSERT OR IGNORE INTO reactions
                SELECT message_id,?,? FROM log_message
                WHERE message_id=? AND user_id!=?""",
                (
                    payload.user_id,
                    str(payload.emoji),
                    payload.message_id,
                    payload.user_id,
                ),
            )


@bot.event
async def on_raw_reaction_remove(
    payload: discord.RawReactionActionEvent,
) -> None:
    if payload.guild_id == GUILD_ID:
        with conn:
            conn.execute(
                """DELETE FROM reactions
                WHERE mid=? AND uid=? AND emoji=?""",
                (payload.message_id, payload.user_id, str(payload.emoji)),
            )


@commands.command()
async def perfil(ctx: commands.Context) -> None:
    uid = ctx.author.id
    User.upsert(db, id=uid, nickname=ctx.author.display_name)
    balance, lvl, rep, status, team = conn.execute(
        """
        SELECT balance,lvl,reputation,status,name FROM users
        LEFT JOIN teams ON uid=id WHERE id=?""",
        (uid,),
    ).fetchone()
    lines = [
        f"Nível {lvl} • {status} • Equipe {team or '-'}",
        f"Saldo {balance} • Reputação {rep}",
    ]
    if lvl:
        lines.append("Conquista: Primeiro ciclo")
    for t, msg, vc, extra, fee in conn.execute(
        """
        SELECT start,messages,voice,bonus,rent FROM ledger
        WHERE uid=? ORDER BY start DESC LIMIT 5""",
        (uid,),
    ):
        lines.append(
            f"<t:{t}:d> Mensagens +{msg} | Voz +{vc} | "
            f"Eventos +{extra} | Aluguel -{fee}"
        )
    await ctx.author.send("\n".join(lines))


@commands.command()
async def equipe(ctx: commands.Context, *, nome: str) -> None:
    """Entre numa equipe pelo nome ou use sair."""
    name = nome.strip().casefold()
    if not name.isalnum() or len(name) > 20:
        await ctx.author.send("Use até 20 letras ou números.")
        return
    with conn:
        conn.execute("DELETE FROM teams WHERE uid=?", (ctx.author.id,))
        if name != "sair":
            conn.execute(
                "INSERT INTO teams VALUES(?,?)", (ctx.author.id, name)
            )
    await ctx.author.send("Equipe atualizada.")


@commands.command()
async def evento(ctx: commands.Context, *, nome: str) -> None:
    """Abra um evento por 24 horas."""
    with conn:
        eid = conn.execute(
            "INSERT INTO events VALUES(NULL,?,?,?)",
            (nome[:60], ctx.author.id, int(time.time()) + 86400),
        ).lastrowid
    await ctx.send(
        f"Evento #{eid} • {nome[:60]}",
        allowed_mentions=discord.AllowedMentions.none(),
    )


@commands.command()
async def presenca(
    ctx: commands.Context, evento: int, participante: discord.Member
) -> None:
    """Confirme presença como organizador autorizado."""
    now = int(time.time())
    if (
        participante.bot
        or participante.id == ctx.author.id
        or not isinstance(ctx.author, discord.Member)
        or not ctx.author.guild_permissions.manage_events
    ):
        await ctx.author.send("Presença não permitida.")
        return
    User.upsert(db, id=participante.id, nickname=participante.display_name)
    with conn:
        added = conn.execute(
            """INSERT OR IGNORE INTO attendance
            SELECT id,?,? FROM events WHERE id=? AND host=? AND expires>?""",
            (participante.id, now, evento, ctx.author.id, now),
        ).rowcount
    await ctx.author.send("Registrado." if added else "Inválido ou duplicado.")


@commands.command()
async def ranking(ctx: commands.Context) -> None:
    row = conn.execute("""SELECT report FROM cycles WHERE report IS NOT NULL
        ORDER BY start DESC LIMIT 1""").fetchone()
    await ctx.author.send(row[0] if row else "Primeiro ciclo em andamento.")


@bot.event
async def on_member_join(member: discord.Member) -> None:
    if member.guild.id == GUILD_ID and not member.bot:
        User.upsert(db, id=member.id, nickname=member.display_name)


@bot.event
async def on_member_remove(member: discord.Member) -> None:
    if member.guild.id == GUILD_ID:
        session = _open_voice_sessions.pop(member.id, None)
        if session:
            session.end(db, int(time.time()))


@bot.event
async def on_command_error(ctx: commands.Context, error: Exception) -> None:
    cause = getattr(error, "original", error)
    if isinstance(error, commands.CommandNotFound):
        return
    if isinstance(error, commands.CheckFailure):
        await ctx.send("Acesso restrito.")
    elif isinstance(cause, discord.Forbidden):
        await ctx.send(
            "Não consegui enviar a resposta privada. Confira suas DMs."
        )
    elif isinstance(cause, ValueError):
        await ctx.send(str(cause))
    elif isinstance(error, commands.UserInputError):
        await ctx.send(f"Confira os argumentos com !help {ctx.invoked_with}.")
    else:
        log.error("Erro no comando", exc_info=cause)
        await ctx.send(
            "Falha no comando. Confira o histórico antes de repetir."
        )


player_command: commands.Command
for player_command in (perfil, equipe, evento, presenca, ranking):
    bot.add_command(player_command)


@commands.command()
async def quando(ctx: commands.Context) -> None:
    """Veja a contagem regressiva do ciclo."""
    _, end = current(conn)
    await ctx.send(f"Fim do ciclo <t:{end}:R> (<t:{end}:F>).")


bot.add_command(quando)

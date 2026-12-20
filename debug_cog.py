from discord.ext import commands
import discord

from models import User, Message, Mention, VoiceSession
from db import Database


def staff(ctx: commands.Context) -> bool:
    if not isinstance(ctx.author, discord.Member):
        return False
    perms = ctx.author.guild_permissions
    return perms.administrator or perms.moderate_members


def fmt_duration(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}m {s}s"


class DebugCog(discord.Cog):
    def __init__(self, bot: commands.Bot, db: "Database"):
        self.bot = bot
        self.db = db

    @commands.check(staff)
    @commands.command()
    async def stats(
        self,
        ctx: commands.Context,
        user: discord.Member | None = None,
    ):
        target = user or ctx.author
        u = User.get(self.db, target.id)
        if not u:
            return await ctx.author.send("Usuário não está no db.")

        ws = Message.word_stats(self.db, target.id)
        voice = VoiceSession.total_time(self.db, target.id)
        received = Mention.received_count(self.db, target.id)
        top = Mention.most_mentioned_by(self.db, target.id)

        lines = [
            f"**{u.nickname}** (`{u.id}`)",
            f"balance: {u.balance} | reputation: {u.reputation} "
            f"| status: {u.status}",
            f"palavras: {ws.total_words} | chars: {ws.total_chars} "
            f"| repetidas: {ws.total_repeated}",
            f"call: {fmt_duration(voice)}",
            f"menções recebidas: {received}",
            "mais mencionado por ele: "
            + (f"<@{top.target_id}> ({top.times}x)" if top else "ninguém"),
        ]
        await ctx.author.send("\n".join(lines))

    @commands.check(staff)
    @commands.command()
    async def messages(
        self,
        ctx: commands.Context,
        hours: int = 24,
        user: discord.Member | None = None,
    ):
        target = user or ctx.author
        since = int(discord.utils.utcnow().timestamp()) - hours * 3600
        count = Message.count_since(self.db, target.id, since)
        await ctx.author.send(
            f"{target.display_name}: **{count}** mensagens "
            f"nas últimas {hours}h",
        )

    @commands.check(staff)
    @commands.command()
    async def channels(
        self,
        ctx: commands.Context,
        user: discord.Member | None = None,
    ):
        target = user or ctx.author
        rows = Message.activity_by_channel(self.db, target.id)
        if not rows:
            return await ctx.author.send("Sem mensagens.")
        text = "\n".join(f"<#{r.channel_id}>: {r.messages}" for r in rows[:15])
        await ctx.author.send(text)

    @commands.check(staff)
    @commands.command()
    async def voice(
        self,
        ctx: commands.Context,
        user: discord.Member | None = None,
    ):
        target = user or ctx.author
        total = VoiceSession.total_time(self.db, target.id)
        await ctx.author.send(
            f"{target.display_name}: **{fmt_duration(total)}** em call",
        )

    @commands.check(staff)
    @commands.command()
    async def top(
        self, ctx: commands.Context, by: str = "balance", limit: int = 10
    ):
        if by not in ("balance", "reputation") or not 1 <= limit <= 25:
            raise commands.BadArgument()
        fn = User.top_by_balance if by == "balance" else User.top_by_reputation
        users = fn(self.db, limit)
        text = "\n".join(
            f"{i}. {u.nickname or u.id}: {getattr(u, by)}"
            for i, u in enumerate(users, 1)
        )
        await ctx.author.send(text or "vazio")

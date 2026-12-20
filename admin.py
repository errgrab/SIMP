import time
from sqlite3 import Connection

import discord
from discord.ext import commands

from config import RENT, REPORT_CHANNEL
from settings import duration, option, save
from economy import adjust, current, length, settle, simulate


class Admin(discord.Cog):
    def __init__(self, db: Connection) -> None:
        self.db = db

    @commands.command()
    async def titulos(self, ctx: commands.Context, anterior: int = 0) -> None:
        """Títulos do último ciclo ou de ciclos anteriores."""
        rows = self.db.execute(
            """SELECT start,title,uid,value FROM titles
            WHERE start=(SELECT start FROM cycles WHERE report IS NOT NULL
            ORDER BY start DESC LIMIT 1 OFFSET ?) ORDER BY title""",
            (max(0, anterior),),
        ).fetchall()
        lines = [f"{name} • <@{uid}> ({v})" for _, name, uid, v in rows]
        if rows:
            lines.insert(0, f"Ciclo de <t:{rows[0][0]}:f>")
        await ctx.author.send("\n".join(lines) or "Sem títulos.")

    @commands.command()
    @commands.has_guild_permissions(administrator=True)
    async def ciclo(self, ctx: commands.Context, *, tempo: str = "") -> None:
        """Veja o ciclo ou configure a duração dos próximos ciclos."""
        start, end = current(self.db)
        if tempo:
            minutos = duration(tempo)
            if not 1 <= minutos <= 525600:
                raise ValueError("Use de 1 a 525600 minutos.")
            with self.db:
                self.db.execute(
                    "REPLACE INTO settings VALUES(1,?)", (minutos,)
                )
        await ctx.author.send(
            f"ID {start} • <t:{start}:f> até <t:{end}:f>\n"
            f"Próximo: {length(self.db)//60} min • "
            f"aluguel {option(self.db, 'aluguel', RENT)}",
        )

    @commands.command()
    @commands.has_guild_permissions(administrator=True)
    async def simular(
        self, ctx: commands.Context, aluguel: int | None = None
    ) -> None:
        """Simule o fechamento com a atividade acumulada."""
        if aluguel is None:
            aluguel = option(self.db, "aluguel", RENT)
        result = simulate(self.db, int(time.time()) // 60 * 60, aluguel)
        await ctx.author.send(result)

    @commands.command()
    @commands.has_guild_permissions(administrator=True)
    async def fechar(self, ctx: commands.Context, confirmar_id: int) -> None:
        """Encerre agora usando o ID de !ciclo. Aplica aluguel."""
        settle(
            self.db,
            int(time.time()) // 60 * 60,
            option(self.db, "aluguel", RENT),
            close=confirmar_id,
        )
        await ctx.author.send("Ciclo encerrado.")

    @commands.command()
    @commands.has_guild_permissions(administrator=True)
    async def ajustar(
        self,
        ctx: commands.Context,
        membro: discord.Member,
        valor: int,
        *,
        motivo: str,
    ) -> None:
        """Some ou desconte saldo com justificativa."""
        result = adjust(self.db, ctx.author.id, membro.id, valor, motivo)
        await ctx.author.send(result)

    @commands.command()
    @commands.has_guild_permissions(administrator=True)
    async def estornar(
        self, ctx: commands.Context, ajuste: int, *, motivo: str
    ) -> None:
        """Reverta um ajuste manual pelo ID."""
        result = adjust(self.db, ctx.author.id, 0, 0, motivo, ajuste)
        await ctx.author.send(result)

    @commands.command()
    @commands.has_guild_permissions(administrator=True)
    async def historico(
        self, ctx: commands.Context, membro: discord.Member
    ) -> None:
        """Veja os dez últimos ajustes manuais."""
        rows = self.db.execute(
            """SELECT id,actor,amount,reason,original
            FROM adjustments WHERE uid=? ORDER BY id DESC LIMIT 10""",
            (membro.id,),
        )
        lines = []
        for aid, actor, amount, reason, original in rows:
            ref = f" estorno #{original}" if original else ""
            lines.append(f"#{aid} <@{actor}> {amount:+}{ref} {reason[:90]}")
        await ctx.author.send("\n".join(lines) or "Sem ajustes.")

    @commands.command(
        aliases=["config", "aluguel", "canal", "aviso", "ping", "punicao"]
    )
    @commands.has_guild_permissions(administrator=True)
    async def configurar(
        self, ctx: commands.Context, *, valor: str = ""
    ) -> None:
        """Use !config, !aluguel 10, !canal #geral ou !aviso 1d."""
        key = ctx.invoked_with
        if key in ("config", "configurar"):
            key, _, valor = valor.partition(" ")
        valor = valor.strip()
        if key == "aluguel" and valor.isdecimal() and int(valor) <= 10**9:
            value = int(valor)
        elif key == "canal":
            value = 0
            if valor != "off":
                channel = await commands.TextChannelConverter().convert(
                    ctx, valor
                )
                if (
                    channel.guild != ctx.guild
                    or not channel.permissions_for(
                        channel.guild.me
                    ).send_messages
                ):
                    raise ValueError(
                        "Escolha um canal onde eu possa enviar mensagens."
                    )
                value = channel.id
        elif key == "aviso":
            value = 0 if valor == "off" else duration(valor)
        elif key in ("ping", "punicao") and valor in ("on", "off"):
            value = int(valor == "on")
        elif not key:
            defaults = {
                "canal": REPORT_CHANNEL,
                "aviso": 1440,
                "ping": 0,
                "punicao": 0,
                "aluguel": RENT,
            }
            text = "\n".join(
                f"{k} = {option(self.db, k, v)}" for k, v in defaults.items()
            )
            await ctx.send(
                text + "\nAviso em minutos. 0 desliga avisos e opções."
            )
            return
        else:
            raise ValueError(
                "Use !aluguel 10, !canal #geral, !aviso 1d, "
                "!ping on ou !punicao on. Desative com off."
            )
        save(self.db, key, value)
        await ctx.send(f"{key} = {value}")

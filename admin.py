import time

import discord
from discord.ext import commands

from config import GUILD_ID
from economy import adjust, configure, current, length, rent_value, settle, simulate
from fs import Store


class Admin(discord.Cog):
    def __init__(self, db: Store) -> None:
        self.db = db

    @discord.slash_command(guild_ids=[GUILD_ID])
    async def titulos(self, ctx: discord.ApplicationContext, anterior: int = 0) -> None:
        """Títulos do último ciclo ou de ciclos anteriores."""
        reports = self.db.reports()
        n = max(0, anterior)
        rows = sorted(
            r
            for r in self.db.state.titles
            if n < len(reports) and r[0] == reports[n][0]
        )
        lines = [f"{name} • <@{uid}> ({v})" for _, name, uid, v in rows]
        if rows:
            lines.insert(0, f"Ciclo de <t:{rows[0][0]}:f>")
        await ctx.respond("\n".join(lines) or "Sem títulos.", ephemeral=True)

    @discord.slash_command(guild_ids=[GUILD_ID])
    @discord.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def ciclo(
        self, ctx: discord.ApplicationContext, minutos: int | None = None
    ) -> None:
        """Veja o ciclo ou configure a duração dos próximos ciclos."""
        start, end = current(self.db)
        if minutos is not None:
            if not 1 <= minutos <= 525600:
                raise ValueError("Use de 1 a 525600 minutos.")
            configure(self.db, minutos)
        await ctx.respond(
            f"ID {start} • <t:{start}:f> até <t:{end}:f>\n"
            f"Próximo: {length(self.db) // 60} min • aluguel {rent_value(self.db)}",
            ephemeral=True,
        )

    @discord.slash_command(guild_ids=[GUILD_ID])
    @discord.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def simular(
        self, ctx: discord.ApplicationContext, aluguel: int | None = None
    ) -> None:
        """Simule o fechamento com a atividade acumulada."""
        await ctx.defer(ephemeral=True)
        result = simulate(
            self.db,
            int(time.time()) // 60 * 60,
            rent_value(self.db) if aluguel is None else aluguel,
        )
        await ctx.respond(result, ephemeral=True)

    @discord.slash_command(guild_ids=[GUILD_ID])
    @discord.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def fechar(self, ctx: discord.ApplicationContext, confirmar_id: int) -> None:
        """Encerre agora usando o ID de /ciclo. Aplica aluguel."""
        await ctx.defer(ephemeral=True)
        settle(
            self.db,
            int(time.time()) // 60 * 60,
            rent_value(self.db),
            close=confirmar_id,
        )
        await ctx.respond("Ciclo encerrado.", ephemeral=True)

    @discord.slash_command(guild_ids=[GUILD_ID])
    @discord.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def ajustar(
        self,
        ctx: discord.ApplicationContext,
        membro: discord.Member,
        valor: int,
        motivo: str,
    ) -> None:
        """Some ou desconte saldo com justificativa."""
        result = adjust(self.db, ctx.author.id, membro.id, valor, motivo)
        await ctx.respond(result, ephemeral=True)

    @discord.slash_command(guild_ids=[GUILD_ID])
    @discord.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def estornar(
        self, ctx: discord.ApplicationContext, ajuste: int, motivo: str
    ) -> None:
        """Reverta um ajuste manual pelo ID."""
        result = adjust(self.db, ctx.author.id, 0, 0, motivo, ajuste)
        await ctx.respond(result, ephemeral=True)

    @discord.slash_command(guild_ids=[GUILD_ID])
    @discord.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def historico(
        self, ctx: discord.ApplicationContext, membro: discord.Member
    ) -> None:
        """Veja os dez últimos ajustes manuais."""
        rows = [
            (i, actor, amount, reason, original)
            for i, uid, actor, amount, reason, original, _ in reversed(
                self.db.state.adjustments
            )
            if uid == membro.id
        ][:10]
        lines = []
        for aid, actor, amount, reason, original in rows:
            ref = f" estorno #{original}" if original else ""
            lines.append(f"#{aid} <@{actor}> {amount:+}{ref} {reason[:90]}")
        await ctx.respond("\n".join(lines) or "Sem ajustes.", ephemeral=True)

    async def cog_command_error(
        self, ctx: discord.ApplicationContext, error: Exception
    ) -> None:
        cause = getattr(error, "original", error)
        if isinstance(cause, ValueError):
            await ctx.respond(str(cause), ephemeral=True)
        elif isinstance(cause, commands.CheckFailure):
            await ctx.respond("Acesso restrito.", ephemeral=True)
        else:
            raise error

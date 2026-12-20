import unittest
from pathlib import Path
from unittest.mock import Mock

import discord
from discord.ext import commands

from db import Database
from economy import settle, simulate, WEEK
from settings import duration, option, reminder, save


class ConfigurationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.database = Database(":memory:")
        self.addCleanup(self.database.close)
        self.db = self.database.connection
        self.db.executescript(Path("sql/schema.sql").read_text())
        self.db.execute("INSERT INTO users(id,balance) VALUES(1,-4)")
        self.db.commit()
        self.database.init_schema()

    def test_upgrade(self) -> None:
        save(self.db, "aluguel", 0)
        self.database.init_schema()
        self.assertEqual(option(self.db, "aluguel", 10), 0)
        self.assertEqual(
            self.db.execute("SELECT balance FROM users").fetchone(), (-4,)
        )
        self.assertEqual(
            self.db.execute("PRAGMA user_version").fetchone(), (3,)
        )

    def test_duration(self) -> None:
        for text in ("1 dia 2 horas 3 minutos", "1d2h3m", "1563", "1563min"):
            self.assertEqual(duration(text), 1563)
        for bad in ("0", "-2h", "2h lixo", "400d", ""):
            with self.assertRaises(ValueError):
                duration(bad)

    def test_warning(self) -> None:
        settle(self.db, 0)
        self.assertIsNone(reminder(self.db, WEEK - 86401))
        self.assertIn(f"<t:{WEEK}:R>", str(reminder(self.db, WEEK - 86400)))
        self.db.execute("INSERT INTO reminders VALUES(0)")
        self.db.commit()
        self.database.init_schema()
        self.assertIsNone(reminder(self.db, WEEK - 30))
        save(self.db, "aviso", 0)
        settle(self.db, WEEK)
        self.assertIsNone(reminder(self.db, 2 * WEEK - 60))

    def test_penalty(self) -> None:
        settle(self.db, 0)
        settle(self.db, WEEK)
        save(self.db, "punicao", 1)
        with self.db:
            self.db.execute("INSERT INTO users(id,balance) VALUES(2,0),(3,1)")
        simulate(self.db, WEEK + 60, 10)
        self.assertEqual(
            self.db.execute("SELECT * FROM penalties").fetchall(), []
        )
        settle(self.db, 2 * WEEK)
        self.assertEqual(
            self.db.execute("SELECT * FROM penalties ORDER BY uid").fetchall(),
            [(WEEK, 1), (WEEK, 2)],
        )

    def test_permissions(self) -> None:
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, DISCORD_TOKEN="test", GUILD_ID="1"):
            from debug_cog import DebugCog, staff
        ctx = Mock(spec=commands.Context)
        ctx.author = Mock(spec=discord.Member)
        for admin, mod in ((False, False), (True, False), (False, True)):
            ctx.author.guild_permissions = discord.Permissions(
                administrator=admin, moderate_members=mod
            )
            self.assertEqual(staff(ctx), admin or mod)
        for cmd in DebugCog.__cog_commands__:
            self.assertIn(staff, cmd.checks)

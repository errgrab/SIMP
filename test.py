import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from economy import WEEK, adjust, configure, current, settle, simulate
from fs import Store
from migrate import TABLES, migrate
from models import Mention, Message, User, VoiceSession


class StoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Store(self.root)
        self.addCleanup(lambda: self.db.close())
        User.upsert(self.db, 10, "Ana")

    def reopen(self):
        self.db.close()
        self.db = Store(self.root)
        return self.db

    def test_core_economy_workflow(self) -> None:
        self.db.set_balance(id=10, balance=100)
        self.db.add_reputation(id=10, delta=7)
        self.assertEqual(User.get(self.db, 10), User(10, "Ana", 100, 7, "active"))

    def test_null_nickname(self) -> None:
        User.upsert(self.db, id=10, nickname=None)
        self.assertEqual(User.get(self.db, 10), User(10, None, 0, 0, "active"))

    def test_missing_user_id_prevents_update(self) -> None:
        with self.assertRaises(TypeError):
            self.db.update_nickname(nickname="unsafe")
        self.assertEqual(User.get(self.db, 10), User(10, "Ana", 0, 0, "active"))

    def test_voice_duration(self) -> None:
        session = VoiceSession.start(self.db, 10, 20, 100)
        session.end(self.db, 130)
        self.assertEqual(VoiceSession.total_time(self.db, 10), 30)

    def attend(self, t):
        eid = self.db.event("E", 20, t + 1)
        self.assertFalse(self.db.attend(eid, 10, t, 21))
        self.assertFalse(self.db.attend(eid, 10, t + 1, 20))
        self.assertTrue(self.db.attend(eid, 10, t, 20))
        self.assertFalse(self.db.attend(eid, 10, t, 20))

    def test_settlement(self):
        db = self.db
        settle(db, 0)
        for t in (1, 2, 61, WEEK):
            db.log_message(10, 1, t, 10, 3, 0, created_at=t)
        db.delete(61)
        for t in range(20):
            db.sample(t * 60, 10, 1, "social" if t < 10 else "solo")
            db.sample(t * 60, 10, 1, "social")
        db.set_team(10, "blue")
        self.attend(100)
        db = self.reopen()
        settle(db, WEEK)
        settle(db, WEEK)
        self.assertEqual(db.state.ledger, [(0, 10, 1, 1, 5, 0, "blue")])
        settle(db, 2 * WEEK)
        self.assertEqual(User.get(self.reopen(), 10), User(10, "Ana", -2, 1, "debt"))

    def test_rollback(self):
        settle(self.db, 0)
        self.attend(100)
        with (
            patch("fs.os.replace", side_effect=OSError("failure")),
            self.assertRaises(OSError),
        ):
            settle(self.db, WEEK)
        self.assertFalse(self.db.state.ledger)
        db = self.reopen()
        self.assertFalse(db.state.ledger)
        settle(db, WEEK)
        self.assertEqual(User.get(db, 10), User(10, "Ana", 5, 1, "active"))

    def test_preview_and_titles(self):
        db = self.db
        settle(db, 0)
        db.log_message(10, 1, 1, 17, 4, 0, created_at=1)
        before = db.state.copy()
        head = (self.root / "economy/current").readlink()
        preview = simulate(db, 60, 50)
        self.assertEqual(before, db.state)
        self.assertEqual(head, (self.root / "economy/current").readlink())
        self.assertIn("Exposed <@10> (17)", preview)
        settle(db, 60, close=0)
        self.assertIn(db.reports()[0][1], preview)
        self.assertEqual(len(db.state.titles), 3)
        self.attend(61)
        self.assertIn("Aluguel cobrado: 50", simulate(db, 120, 50))
        settle(db, 120, close=60)
        self.assertEqual({r[0] for r in db.state.titles}, {0, 60})

    def test_config_and_retry(self):
        db = self.db
        settle(db, 0)
        configure(db, 5)
        self.assertEqual(current(db), (0, WEEK))
        settle(db, 60, close=0)
        self.assertEqual(current(db), (60, 360))
        with self.assertRaises(ValueError):
            settle(db, 120, close=0)
        settle(db, 660)
        self.assertEqual(current(db), (660, 960))

    def test_reversal(self):
        adjust(self.db, 42, 10, -5, "correction")
        self.assertEqual(User.get(self.db, 10), User(10, "Ana", -5, 0, "debt"))
        adjust(self.db, 43, 0, 0, "undo", 1)
        db = self.reopen()
        with self.assertRaises(ValueError):
            adjust(db, 43, 0, 0, "retry", 1)
        self.assertEqual(User.get(db, 10), User(10, "Ana", 0, 0, "active"))
        self.assertEqual(
            [(r[2], r[5]) for r in db.state.adjustments], [(42, None), (43, 1)]
        )

    def test_relative_root(self):
        from contextlib import chdir

        with chdir(self.root), closing(Store("simp")) as d:
            settle(d, 0)
            self.assertTrue(Path("simp/economy/current/accounts").is_file())

    def test_torn_tail(self):
        self.db.log_message(10, 1, 1, 8, 3, 0, created_at=0)
        path = self.db.user(10) / "messages/19700101"
        with path.open("ab") as f:
            f.write(b"bad tail")
        self.reopen().log_message(10, 1, 2, 8, 3, 0, created_at=10)
        self.assertEqual(set(self.reopen().messages), {1, 2})

    def test_single_writer(self):
        with self.assertRaises(BlockingIOError):
            Store(self.root)

    def test_debug_and_replay(self):
        db = self.db
        db.upsert_user(20, None)
        for _ in range(2):
            Message.log(db, 10, 5, 77, 27, 7, 2)
            Mention.log(db, 10, 5, 77, 20)
            db.react(77, 20, "😀")
            db.react(77, 10, "😀")
        db = self.reopen()
        self.assertEqual(db.reactions, {(77, 20, "😀")})
        db.react(77, 20, "😀", False)
        self.assertFalse(self.reopen().reactions)
        self.assertEqual(Message.word_stats(self.db, 10).total_chars, 27)
        self.assertEqual(Message.count_since(self.db, 10, 0), 1)
        self.assertEqual(Mention.received_count(self.db, 20), 1)
        self.assertEqual(Mention.most_mentioned_by(self.db, 10).target_id, 20)

    def test_caps_and_frozen(self):
        db = self.db
        settle(db, 0)
        for i in range(140):
            db.sample(i * 60, 10, 1, "social")
            db.log_message(10, 1, i, 1, 0, 0, media="image", created_at=i * 60)
        db.set_status(10, "frozen")
        self.assertIn("0 jogadores", simulate(db, WEEK, 10))
        db.set_status(10, "active")
        settle(db, WEEK)
        self.assertEqual(db.account(10)[:2], (42, 1))


class MigrationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "simp.db"
        self.dest = self.src.with_name("simp")
        with closing(sqlite3.connect(self.src)) as c:
            c.executescript(Path(__file__).with_name("schema_v2.sql").read_text())
            c.executescript("""
            INSERT INTO users VALUES(10,'Ana',3,80,5,'active'),(20,NULL,0,0,0,'inactive');
            INSERT INTO log_message VALUES(4,10,2,40,15,4,1,1,110);
            INSERT INTO details VALUES(40,'image',12,1);
            INSERT INTO reactions VALUES(40,20,'💜');
            INSERT INTO log_mention VALUES(5,10,2,40,20,110);
            INSERT INTO log_voice VALUES(6,10,2,90,100,10),(7,10,2,110,NULL,NULL);
            INSERT INTO heartbeat VALUES(10,120);
            INSERT INTO minutes VALUES(120,10,2,'social');
            INSERT INTO teams VALUES(10,'team');
            INSERT INTO events VALUES(9,'party',20,200);
            INSERT INTO attendance VALUES(9,10,111);
            INSERT INTO cycles VALUES(0,100,'report',1),(100,200,NULL,0);
            INSERT INTO ledger VALUES(0,10,3,1,5,0,'team');
            INSERT INTO titles VALUES(0,'MVP',10,9);
            INSERT INTO settings VALUES(1,5);
            """)
            c.execute(
                "INSERT INTO adjustments VALUES(17,10,20,4,?,NULL,99)",
                ("a\tb\n\\N\r🐈",),
            )
            c.commit()

    def test_full_migration(self):
        counts = migrate(self.src, self.dest)
        self.assertEqual(counts.keys(), TABLES.keys())
        self.assertTrue(all(counts.values()))
        with closing(Store(self.dest)) as d:
            self.assertEqual(d.account(10), (80, 3, 5, "active"))
            self.assertEqual(d.sent, {0})
            self.assertEqual(d.heartbeats[10], 120)
            self.assertEqual(d.open_voice_sessions(), [(7, 10, 2, 110)])
            d.end_voice_session(7, 120)
            self.assertEqual(VoiceSession.total_time(d, 10), 20)
            adjust(d, 20, 0, 0, "undo", 17)
            settle(d, 200)
            self.assertEqual(d.account(10), (71, 4, 6, "active"))
            self.assertEqual(current(d), (200, 500))
        with self.assertRaises(FileExistsError):
            migrate(self.src, self.dest)
        with closing(sqlite3.connect(self.src)) as c:
            self.assertEqual(
                c.execute("SELECT balance FROM users WHERE id=10").fetchone(), (80,)
            )

    def test_failed_verify_never_publishes(self):
        with (
            patch("migrate.verify", side_effect=ValueError),
            self.assertRaises(ValueError),
        ):
            migrate(self.src, self.dest)
        self.assertFalse(self.dest.exists())


class ControlTest(unittest.IsolatedAsyncioTestCase):
    async def test_pipe(self):
        import asyncio
        from unittest.mock import AsyncMock

        from control import serve

        with tempfile.TemporaryDirectory() as root, closing(Store(root)) as db:
            db.upsert_user(42, "Ana")
            task = asyncio.create_task(serve(db, AsyncMock()))
            await asyncio.sleep(0)
            pipe = db.root / "run/ctl"
            self.assertTrue(pipe.is_fifo())
            self.assertEqual(pipe.stat().st_mode & 0o777, 0o600)
            try:
                pipe.write_text("adjust 42 3 test change\n")
                async with asyncio.timeout(2):
                    while not (db.root / "run/result").exists():
                        await asyncio.sleep(0.01)
                self.assertEqual(db.account(42)[0], 3)
                self.assertIn("balance\t3", (db.user(42) / "status").read_text())
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task


if __name__ == "__main__":
    unittest.main()

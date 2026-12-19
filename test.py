import unittest

from db import Database
from economy import WEEK, adjust, current, settle, simulate
import sqlite3
from models import User, VoiceSession


class DatabaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.addCleanup(self.db.close)
        self.db.init_schema()
        User.upsert(self.db, id=10, nickname="Ana")

    def test_core_economy_workflow(self) -> None:
        self.db.set_balance(id=10, balance=100)
        self.db.add_reputation(id=10, delta=7)
        self.assertEqual(
            User.get(self.db, 10), User(10, "Ana", 100, 7, "active")
        )

    def test_null_nickname(self) -> None:
        User.upsert(self.db, id=10, nickname=None)
        self.assertEqual(User.get(self.db, 10), User(10, None, 0, 0, "active"))

    def test_missing_user_id_prevents_update(self) -> None:
        with self.assertRaises(TypeError):
            self.db.update_nickname(nickname="unsafe")
        self.assertEqual(
            User.get(self.db, 10), User(10, "Ana", 0, 0, "active")
        )

    def test_voice_duration(self) -> None:
        session = VoiceSession.start(self.db, 10, 20, 100)
        session.end(self.db, 130)
        self.assertEqual(VoiceSession.total_time(self.db, 10), 30)

    def test_settlement(self) -> None:
        self.db.init_schema()
        db = self.db.connection
        settle(db, 0)
        with db:
            for t in (1, 2, 61, WEEK):
                db.execute(
                    """INSERT INTO log_message
                    (user_id,channel_id,message_id,chars,words,created_at)
                    VALUES(10,1,?,10,3,?)""",
                    (t, t),
                )
            db.execute("INSERT INTO details VALUES(61,'image',NULL,1)")
            for t in range(20):
                db.execute(
                    "INSERT INTO minutes VALUES(?,10,1,?)",
                    (t * 60, "social" if t < 10 else "solo"),
                )
            db.execute("INSERT INTO teams VALUES(10,'blue')")
            db.execute("INSERT INTO attendance VALUES(1,10,100)")
        settle(db, WEEK)
        settle(db, WEEK)
        self.assertEqual(
            db.execute("SELECT * FROM ledger").fetchall(),
            [(0, 10, 1, 1, 5, 0, "blue")],
        )
        settle(db, 2 * WEEK)
        self.assertEqual(User.get(self.db, 10), User(10, "Ana", -2, 1, "debt"))

    def test_rollback(self) -> None:
        db = self.db.connection
        settle(db, 0)
        with db:
            db.execute("INSERT INTO attendance VALUES(1,10,100)")
            db.execute("""CREATE TRIGGER fail BEFORE UPDATE ON users
                BEGIN SELECT RAISE(ABORT,'failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            settle(db, WEEK)
        self.assertEqual(db.execute("SELECT * FROM ledger").fetchall(), [])
        db.execute("DROP TRIGGER fail")
        settle(db, WEEK)
        self.assertEqual(
            User.get(self.db, 10), User(10, "Ana", 5, 1, "active")
        )

    def test_preview_and_titles(self) -> None:
        db = self.db.connection
        settle(db, 0)
        with db:
            db.execute("""INSERT INTO log_message
                (user_id,channel_id,message_id,chars,words,created_at)
                VALUES(10,1,1,17,4,1)""")
        before = list(db.iterdump())
        preview = simulate(db, 60, 50)
        self.assertEqual(before, list(db.iterdump()))
        self.assertIn("Exposed <@10> (17)", preview)
        settle(db, 60, close=0)
        self.assertIn(
            db.execute("SELECT report FROM cycles WHERE start=0").fetchone()[
                0
            ],
            preview,
        )
        self.assertEqual(
            db.execute("SELECT count(*) FROM titles").fetchone(), (3,)
        )
        with db:
            db.execute("INSERT INTO attendance VALUES(1,10,61)")
        self.assertIn("Aluguel cobrado: 50", simulate(db, 120, 50))
        settle(db, 120, close=60)
        self.assertEqual(
            db.execute("SELECT count(DISTINCT start) FROM titles").fetchone(),
            (2,),
        )

    def test_config_and_retry(self) -> None:
        db = self.db.connection
        settle(db, 0)
        with db:
            db.execute("INSERT INTO settings VALUES(1,5)")
        self.assertEqual(current(db), (0, WEEK))
        settle(db, 60, close=0)
        self.assertEqual(current(db), (60, 360))
        with self.assertRaises(ValueError):
            settle(db, 120, close=0)
        settle(db, 660)
        self.assertEqual(current(db), (660, 960))

    def test_reversal(self) -> None:
        db = self.db.connection
        adjust(db, 42, 10, -5, "correction")
        self.assertEqual(User.get(self.db, 10), User(10, "Ana", -5, 0, "debt"))
        adjust(db, 43, 0, 0, "undo", 1)
        with self.assertRaises(ValueError):
            adjust(db, 43, 0, 0, "retry", 1)
        self.assertEqual(
            User.get(self.db, 10), User(10, "Ana", 0, 0, "active")
        )
        self.assertEqual(
            db.execute(
                "SELECT actor,original FROM adjustments ORDER BY id"
            ).fetchall(),
            [(42, None), (43, 1)],
        )


if __name__ == "__main__":
    unittest.main()

import unittest

from db import Database
from economy import settle, WEEK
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


if __name__ == "__main__":
    unittest.main()

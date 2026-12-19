import unittest

from db import Database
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


if __name__ == "__main__":
    unittest.main()

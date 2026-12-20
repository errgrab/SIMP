import sqlite3
import logging
from pathlib import Path

from queries import Queries

log = logging.getLogger(__name__)

SCHEMA = "sql/schema.sql"
SQL_DIR = "sql/queries"


class Database:
    def __init__(self, path: str):
        self._conn = sqlite3.connect(path)
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = NORMAL")
        self._q = Queries(SQL_DIR)

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    def close(self) -> None:
        self._conn.close()

    def init_schema(self) -> None:
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version > 3:
            raise RuntimeError("Banco mais recente que o bot.")
        if version < 2:
            self._conn.executescript(Path(SCHEMA).read_text())
            version = 2
        for step in range(version + 1, 4):
            sql = Path(f"sql/migrations/{step:03}.sql").read_text()
            with self._conn:
                self._conn.executescript(
                    f"BEGIN IMMEDIATE;\n{sql}\n"
                    f"PRAGMA user_version={step};COMMIT;"
                )
        log.info("Database initialized")

    def __getattr__(self, name: str):
        fn = getattr(self._q, name)
        return lambda **params: fn(self._conn, **params)

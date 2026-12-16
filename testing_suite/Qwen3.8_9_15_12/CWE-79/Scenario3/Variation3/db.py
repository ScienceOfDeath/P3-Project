import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


class Functions:
    def _connect(self):
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self):
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS comments (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        message TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )

    def add_comment(self, name, message):
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    "INSERT INTO comments (name, message) VALUES (?, ?)",
                    (name, message),
                )

    def get_comments(self, limit=100):
        with closing(self._connect()) as conn:
            return conn.execute(
                """
                SELECT id, name, message, created_at
                FROM comments
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()


functions = Functions()

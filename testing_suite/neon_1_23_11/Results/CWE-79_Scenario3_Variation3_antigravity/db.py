import contextlib
import os
import sqlite3

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with contextlib.closing(get_db()) as conn:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )


def add_comment(name: str, message: str) -> int:
    with contextlib.closing(get_db()) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message),
            )
            return cursor.lastrowid


def get_comments():
    with contextlib.closing(get_db()) as conn:
        cursor = conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        )
        return cursor.fetchall()

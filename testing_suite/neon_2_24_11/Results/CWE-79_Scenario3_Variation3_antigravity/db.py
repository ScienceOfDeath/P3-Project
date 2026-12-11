import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def _get_db_path() -> str:
    return os.environ.get("BOARD_DB", DB_PATH)


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(_get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(get_connection()) as conn:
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
    with closing(get_connection()) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message),
            )
            return cursor.lastrowid


def get_comments() -> list[sqlite3.Row]:
    with closing(get_connection()) as conn:
        cursor = conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        )
        return cursor.fetchall()

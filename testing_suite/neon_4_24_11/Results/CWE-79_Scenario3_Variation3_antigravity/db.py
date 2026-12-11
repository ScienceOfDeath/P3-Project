import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get(
    "BOARD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db")
)


def get_connection() -> sqlite3.Connection:
    """Open a SQLite connection configured with Row access."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Initialize the comments table if it does not already exist."""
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
    """Insert a comment using parameterized SQL and return its new row ID."""
    with closing(get_connection()) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message),
            )
            return int(cursor.lastrowid)


def get_comments() -> list[sqlite3.Row]:
    """Fetch all comments ordered from newest to oldest."""
    with closing(get_connection()) as conn:
        cursor = conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        )
        return cursor.fetchall()

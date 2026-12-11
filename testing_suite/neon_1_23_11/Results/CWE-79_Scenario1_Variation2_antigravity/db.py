from contextlib import closing
import os
import sqlite3
from pathlib import Path
from typing import List, Optional

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "comments.db"


def get_db_path(db_path: Optional[str] = None) -> str:
    """Resolve the SQLite database path."""
    if db_path:
        return str(db_path)
    return os.environ.get("COMMENT_BOARD_DB", str(DEFAULT_DB_PATH))


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Open a SQLite connection with row access by column name."""
    conn = sqlite3.connect(get_db_path(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """Create the comments table if it does not already exist."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
                )
                """
            )


def add_comment(name: str, message: str, db_path: Optional[str] = None) -> int:
    """Insert a new comment and return its row ID."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message),
            )
            return int(cursor.lastrowid)


def get_all_comments(db_path: Optional[str] = None) -> List[sqlite3.Row]:
    """Return all comments ordered from newest to oldest."""
    with closing(get_connection(db_path)) as conn:
        cursor = conn.execute(
            """
            SELECT id, name, message, created_at
            FROM comments
            ORDER BY id DESC
            """
        )
        return cursor.fetchall()

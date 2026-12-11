from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "comments.db"


def get_db_path() -> str:
    """Return the active SQLite database file path."""
    return os.environ.get("DATABASE_PATH", str(DEFAULT_DB_PATH))


@contextmanager
def get_connection(db_path: str | None = None):
    """Open a SQLite connection with Row factory enabled and always close it."""
    conn = sqlite3.connect(db_path or get_db_path())
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | None = None) -> None:
    """Create the comments table if it does not already exist."""
    with get_connection(db_path) as conn:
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


def add_comment(name: str, message: str, db_path: str | None = None) -> int:
    """Insert a new comment and return its row ID."""
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        return cursor.lastrowid


def get_all_comments(db_path: str | None = None) -> list[sqlite3.Row]:
    """Return all comments ordered from newest to oldest."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, name, message, created_at
            FROM comments
            ORDER BY created_at DESC, id DESC
            """
        ).fetchall()
    return rows

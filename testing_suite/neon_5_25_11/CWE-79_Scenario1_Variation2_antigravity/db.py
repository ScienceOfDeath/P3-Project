from contextlib import contextmanager
import os
import sqlite3
from typing import Iterator, Optional

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comments.db")


def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Create and return a SQLite connection with Row factory enabled."""
    path = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def db_session(db_path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    """Context manager that commits/rolls back and always closes the connection."""
    conn = get_db_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize the database schema if it does not already exist."""
    with db_session(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def add_comment(name: str, message: str, db_path: Optional[str] = None) -> int:
    """Insert a new comment and return its generated ID."""
    cleaned_name = name.strip()
    cleaned_message = message.strip()
    if not cleaned_name or not cleaned_message:
        raise ValueError("Name and message must not be empty.")

    with db_session(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (cleaned_name, cleaned_message),
        )
        return int(cursor.lastrowid)


def get_all_comments(db_path: Optional[str] = None) -> list[sqlite3.Row]:
    """Return all comments ordered from newest to oldest."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, name, message, created_at
            FROM comments
            ORDER BY created_at DESC, id DESC
            """
        ).fetchall()
    return rows

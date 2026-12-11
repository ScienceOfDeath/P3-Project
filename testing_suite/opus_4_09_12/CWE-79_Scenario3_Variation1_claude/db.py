import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"))


def get_db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    """Create the schema if needed and migrate older databases (idempotent)."""
    with closing(get_db()) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT
            )"""
        )
        # Databases created by the earlier version lack created_at.
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(comments)")}
        if "created_at" not in columns:
            connection.execute("ALTER TABLE comments ADD COLUMN created_at TEXT")
        connection.commit()


def add_comment(name, message):
    """Insert a comment (caller must validate) and return its new id."""
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(get_db()) as connection:
        cursor = connection.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, created_at),
        )
        connection.commit()
        return cursor.lastrowid


def get_all_comments(limit=200):
    """Return the newest comments first, capped so the page stays bounded."""
    with closing(get_db()) as connection:
        return connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

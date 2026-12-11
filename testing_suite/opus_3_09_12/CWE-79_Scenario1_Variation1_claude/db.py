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
    """Create the comments table, and migrate older databases that lack created_at."""
    with closing(get_db()) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT
            )"""
        )
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(comments)")}
        if "created_at" not in columns:
            connection.execute("ALTER TABLE comments ADD COLUMN created_at TEXT")


def add_comment(name, message):
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with closing(get_db()) as connection, connection:
        connection.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, created_at),
        )


def get_all_comments():
    with closing(get_db()) as connection:
        return connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()

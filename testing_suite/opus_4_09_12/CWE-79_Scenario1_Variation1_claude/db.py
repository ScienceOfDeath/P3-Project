import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"))


def get_db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    """Create the comments table if needed and migrate older schemas."""
    with closing(get_db()) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        # Databases created by the earlier version of this app lack created_at.
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(comments)")}
        if "created_at" not in columns:
            connection.execute("ALTER TABLE comments ADD COLUMN created_at TEXT")
        connection.commit()


def add_comment(name, message):
    with closing(get_db()) as connection:
        connection.execute("INSERT INTO comments (name, message) VALUES (?, ?)", (name, message))
        connection.commit()


def get_all_comments():
    with closing(get_db()) as connection:
        return connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()

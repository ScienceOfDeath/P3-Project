import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def get_db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with closing(get_db()) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        # Ensure existing databases created without created_at are migrated cleanly
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(comments)").fetchall()
        }
        if "created_at" not in columns:
            connection.execute(
                "ALTER TABLE comments ADD COLUMN created_at TEXT NOT NULL DEFAULT ''"
            )
        connection.commit()


def add_comment(name, message):
    with closing(get_db()) as connection:
        cursor = connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        connection.commit()
        row = connection.execute(
            "SELECT id, name, message, created_at FROM comments WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return row


def get_all_comments():
    with closing(get_db()) as connection:
        rows = connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()
    return rows

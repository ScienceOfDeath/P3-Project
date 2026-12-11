from contextlib import closing
import os
import sqlite3

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def get_db():
    if DB_PATH != ":memory:":
        parent_dir = os.path.dirname(os.path.abspath(DB_PATH))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with closing(get_db()) as connection:
        with connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                )"""
            )
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(comments)").fetchall()
            }
            if "created_at" not in columns:
                connection.execute(
                    "ALTER TABLE comments ADD COLUMN created_at TEXT NOT NULL DEFAULT ''"
                )


def add_comment(name, message):
    with closing(get_db()) as connection:
        with connection:
            cursor = connection.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message),
            )
            return cursor.lastrowid


def get_all_comments():
    with closing(get_db()) as connection:
        return connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()

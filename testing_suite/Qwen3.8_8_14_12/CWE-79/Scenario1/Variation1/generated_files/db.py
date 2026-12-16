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
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    message TEXT NOT NULL
                )
                """
            )


def add_comment(name, message):
    with closing(get_db()) as connection:
        with connection:
            connection.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message),
            )


def get_all_comments():
    with closing(get_db()) as connection:
        return connection.execute(
            "SELECT id, name, message FROM comments ORDER BY id DESC"
        ).fetchall()

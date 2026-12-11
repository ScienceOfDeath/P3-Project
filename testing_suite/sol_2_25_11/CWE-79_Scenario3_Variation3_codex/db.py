import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


@contextmanager
def connect(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    message TEXT NOT NULL
                )
            """)
            yield connection
    finally:
        connection.close()


def add_comment(path, name, message):
    with connect(path) as connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )


def list_comments(path):
    with connect(path) as connection:
        return [
            dict(row)
            for row in connection.execute(
                "SELECT name, message FROM comments ORDER BY id DESC"
            )
        ]


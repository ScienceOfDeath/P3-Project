from contextlib import contextmanager, closing
import os
import sqlite3

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


@contextmanager
def connect(path):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )
        yield connection


def insert_comment(path, name, message):
    with connect(path) as connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )


def list_comments(path):
    with connect(path) as connection:
        rows = connection.execute("SELECT name, message FROM comments ORDER BY id DESC")
        return [dict(row) for row in rows]


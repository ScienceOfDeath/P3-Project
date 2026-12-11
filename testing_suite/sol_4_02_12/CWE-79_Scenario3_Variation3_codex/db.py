import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def init_db():
    with closing(sqlite3.connect(DB_PATH)) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )
        connection.commit()


def insert_comment(name, message):
    with closing(sqlite3.connect(DB_PATH)) as connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )
        connection.commit()


def get_comments():
    with closing(sqlite3.connect(DB_PATH)) as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute(
            "SELECT name, message FROM comments ORDER BY rowid DESC"
        ).fetchall()

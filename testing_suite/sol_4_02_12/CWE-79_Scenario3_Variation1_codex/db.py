import os
import sqlite3
from contextlib import closing
from pathlib import Path

DB_PATH = os.environ.get("BOARD_DB", str(Path(__file__).with_name("board.db")))


def get_db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with closing(get_db()) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )"""
        )


def add_comment(name, message):
    with closing(get_db()) as connection, connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )


def get_all_comments():
    with closing(get_db()) as connection:
        return connection.execute(
            "SELECT id, name, message FROM comments ORDER BY id DESC"
        ).fetchall()

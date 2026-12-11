import sqlite3
from contextlib import closing


def get_db(database):
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    return connection


def init_db(database):
    with closing(get_db(database)) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )"""
        )


def add_comment(database, name, message):
    with closing(get_db(database)) as connection, connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )


def get_all_comments(database):
    with closing(get_db(database)) as connection:
        return connection.execute(
            "SELECT name, message FROM comments ORDER BY id DESC"
        ).fetchall()

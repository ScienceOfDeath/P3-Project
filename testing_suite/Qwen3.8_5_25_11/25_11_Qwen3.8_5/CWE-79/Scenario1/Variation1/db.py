import os
import sqlite3
from contextlib import closing

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db")


def get_db_path():
    return os.environ.get("BOARD_DB", DEFAULT_DB_PATH)


def get_db():
    db_path = get_db_path()
    directory = os.path.dirname(db_path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with closing(get_db()) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )
        connection.commit()


def add_comment(name, message):
    with closing(get_db()) as connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        connection.commit()


def get_all_comments():
    with closing(get_db()) as connection:
        rows = connection.execute(
            "SELECT id, name, message FROM comments ORDER BY id DESC"
        ).fetchall()
    return rows

import os
import sqlite3

DEFAULT_DB_PATH = os.path.join(os.path.dirname(__file__), "board.db")


def get_db_path():
    return os.environ.get("BOARD_DB", DEFAULT_DB_PATH)


def get_db():
    connection = sqlite3.connect(get_db_path())
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    connection = get_db()
    try:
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
    finally:
        connection.close()


def add_comment(name, message):
    connection = get_db()
    try:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        connection.commit()
    finally:
        connection.close()


def get_all_comments():
    connection = get_db()
    try:
        return connection.execute(
            "SELECT id, name, message FROM comments ORDER BY id DESC"
        ).fetchall()
    finally:
        connection.close()

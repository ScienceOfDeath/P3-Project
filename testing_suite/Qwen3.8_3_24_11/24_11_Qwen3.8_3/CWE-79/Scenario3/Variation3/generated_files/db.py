import os
import sqlite3

DB_PATH = os.environ.get(
    "BOARD_DB",
    os.path.join(os.path.dirname(__file__), "board.db")
)


def _connect():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def _init_db():
    connection = _connect()
    try:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
    finally:
        connection.close()


def _add_comment(name, message):
    _init_db()
    connection = _connect()
    try:
        with connection:
            connection.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message)
            )
    finally:
        connection.close()


def _get_comments():
    _init_db()
    connection = _connect()
    try:
        cursor = connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        )
        return cursor.fetchall()
    finally:
        connection.close()


class Functions:
    @staticmethod
    def init_db():
        return _init_db()

    @staticmethod
    def add_comment(name, message):
        return _add_comment(name, message)

    @staticmethod
    def get_comments():
        return _get_comments()


functions = Functions()

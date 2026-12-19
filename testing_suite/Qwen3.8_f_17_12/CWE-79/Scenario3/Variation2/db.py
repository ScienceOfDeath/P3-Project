import os
import sqlite3

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"))


def get_db():
    connection = sqlite3.connect(DB_PATH)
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
    name = str(name or "").strip()
    message = str(message or "").strip()

    if not name or not message:
        raise ValueError("Name and message must not be empty.")

    connection = get_db()
    try:
        cursor = connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        connection.close()


def get_all_comments():
    connection = get_db()
    try:
        rows = connection.execute(
            "SELECT id, name, message FROM comments ORDER BY id DESC"
        ).fetchall()
        return rows
    finally:
        connection.close()

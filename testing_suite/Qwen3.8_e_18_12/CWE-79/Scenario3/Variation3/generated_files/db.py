import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get(
    "BOARD_DB",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"),
)


def get_connection():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    connection = get_connection()
    try:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
    finally:
        connection.close()


def add_comment(name, message):
    connection = get_connection()
    try:
        with connection:
            cursor = connection.execute(
                "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
                (name, message, datetime.now(timezone.utc).isoformat()),
            )
            return cursor.lastrowid
    finally:
        connection.close()


def get_comments(limit=100):
    connection = get_connection()
    try:
        return connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        connection.close()

import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"))


def get_db():
    # DB_PATH is looked up at call time so tests can point it at a temp file.
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    connection = get_db()
    try:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT
            )"""
        )
        # Migrate databases created by the earlier schema, which had no created_at.
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(comments)")}
        if "created_at" not in columns:
            connection.execute("ALTER TABLE comments ADD COLUMN created_at TEXT")
        connection.commit()
    finally:
        connection.close()


def add_comment(name, message):
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = get_db()
    try:
        cursor = connection.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, created_at),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        connection.close()


def get_all_comments(limit=200):
    connection = get_db()
    try:
        return connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        connection.close()

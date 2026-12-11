from datetime import datetime, timezone
import os
import sqlite3

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def get_db():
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
                created_at TEXT NOT NULL DEFAULT ''
            )"""
        )
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(comments)").fetchall()
        }
        if "created_at" not in columns:
            connection.execute("ALTER TABLE comments ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
        connection.commit()
    finally:
        connection.close()


def add_comment(name, message):
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    connection = get_db()
    try:
        cursor = connection.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, created_at),
        )
        connection.commit()
        return {
            "id": cursor.lastrowid,
            "name": name,
            "message": message,
            "created_at": created_at,
        }
    finally:
        connection.close()


def get_all_comments():
    connection = get_db()
    try:
        rows = connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()
        return rows
    finally:
        connection.close()

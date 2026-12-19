import os
import sqlite3

DB_PATH = os.environ.get(
    "BOARD_DB",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db")
)


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )


def add_comment(name, message):
    name = (name or "").strip()
    message = (message or "").strip()

    if not name or not message:
        return None
    if len(name) > 100 or len(message) > 2000:
        return None

    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message)
        )
        return cursor.lastrowid


def get_comments(limit=100):
    with get_connection() as conn:
        return conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()


def clear_comments():
    with get_connection() as conn:
        conn.execute("DELETE FROM comments")
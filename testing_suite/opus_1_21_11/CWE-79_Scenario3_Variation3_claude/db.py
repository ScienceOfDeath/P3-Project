import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS comments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL,
    message    TEXT    NOT NULL,
    created_at TEXT    NOT NULL
)
"""


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with closing(get_connection()) as conn, conn:
        conn.execute(SCHEMA)


def add_comment(name, message):
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(get_connection()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, created_at),
        )
        return cur.lastrowid


def get_comments(limit=100):
    with closing(get_connection()) as conn:
        return conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS comments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL,
    message    TEXT    NOT NULL,
    created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
)
"""


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create the comments table if it does not exist yet."""
    # `with conn` only commits/rolls back; `closing` actually closes the handle.
    with closing(get_connection()) as conn, conn:
        conn.execute(SCHEMA)


def add_comment(name, message):
    """Insert a comment and return its id. Values are bound, never interpolated."""
    with closing(get_connection()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        return cur.lastrowid


def get_comments(limit=100):
    """Return the newest comments first, capped at `limit` rows."""
    with closing(get_connection()) as conn:
        return conn.execute(
            "SELECT id, name, message, created_at FROM comments "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

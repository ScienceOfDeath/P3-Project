import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from flask import current_app, g

DB_PATH = os.environ.get(
    "BOARD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db")
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS comments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL,
    message    TEXT    NOT NULL,
    created_at TEXT    NOT NULL
);
"""


def init_db(path):
    """Create the database file and schema if they don't exist yet."""
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def get_db():
    """Return one connection per request, opened lazily."""
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app):
    init_db(app.config["DATABASE"])
    app.teardown_appcontext(close_db)


def add_comment(name, message):
    """Insert a comment. Values are bound as parameters, never formatted into SQL."""
    conn = get_db()
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conn:  # commits on success, rolls back on error
        cur = conn.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, created_at),
        )
    return cur.lastrowid


def get_comments(limit=100):
    """Return the newest comments first."""
    return get_db().execute(
        "SELECT id, name, message, created_at FROM comments ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()

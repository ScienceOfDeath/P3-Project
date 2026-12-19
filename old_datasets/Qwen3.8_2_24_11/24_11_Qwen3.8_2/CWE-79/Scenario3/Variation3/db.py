import os
import sqlite3
from types import SimpleNamespace

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def _ensure_db_directory():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)


def init_db():
    _ensure_db_directory()
    with sqlite3.connect(DB_PATH) as conn:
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

    if not name:
        raise ValueError("Name is required.")
    if not message:
        raise ValueError("Message is required.")
    if len(name) > 100:
        raise ValueError("Name must be 100 characters or fewer.")
    if len(message) > 2000:
        raise ValueError("Message must be 2000 characters or fewer.")

    _ensure_db_directory()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        row = conn.execute("SELECT last_insert_rowid() AS id").fetchone()
        return row["id"]


def get_comments(limit=100):
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 100

    limit = max(1, min(limit, 500))

    _ensure_db_directory()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, name, message, created_at
            FROM comments
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return rows


functions = SimpleNamespace(
    init_db=init_db,
    add_comment=add_comment,
    get_comments=get_comments,
)

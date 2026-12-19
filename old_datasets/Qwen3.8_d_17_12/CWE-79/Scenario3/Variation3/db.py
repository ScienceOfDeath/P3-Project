import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.environ.get(
    "BOARD_DB",
    os.path.join(os.path.dirname(__file__), "board.db"),
)


@contextmanager
def _get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with _get_db() as db:
        db.execute(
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
    with _get_db() as db:
        cursor = db.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        return cursor.lastrowid


def get_comments():
    with _get_db() as db:
        return db.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()


def get_comment(comment_id):
    with _get_db() as db:
        return db.execute(
            "SELECT id, name, message, created_at FROM comments WHERE id = ?",
            (comment_id,),
        ).fetchone()


class _Functions:
    @staticmethod
    def init_db():
        return init_db()

    @staticmethod
    def add_comment(name, message):
        return add_comment(name, message)

    @staticmethod
    def get_comments():
        return get_comments()

    @staticmethod
    def get_comment(comment_id):
        return get_comment(comment_id)


functions = _Functions()

import os
import sqlite3
import threading
from datetime import datetime, timezone

DB_PATH = os.environ.get("BOARD_DB") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "board.db"
)

if DB_PATH != ":memory:":
    _db_dir = os.path.dirname(DB_PATH)
    if _db_dir:
        os.makedirs(_db_dir, exist_ok=True)

_memory_connection = None
_memory_lock = threading.Lock()


def _get_connection():
    global _memory_connection

    if DB_PATH == ":memory:":
        with _memory_lock:
            if _memory_connection is None:
                _memory_connection = sqlite3.connect(
                    ":memory:", check_same_thread=False
                )
                _memory_connection.row_factory = sqlite3.Row
            return _memory_connection

    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def _execute(sql, params=()):
    connection = _get_connection()
    try:
        with connection:
            connection.execute(sql, params)
    finally:
        if DB_PATH != ":memory:":
            connection.close()


def _query(sql, params=()):
    connection = _get_connection()
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        if DB_PATH != ":memory:":
            connection.close()


class _Functions:
    @staticmethod
    def init_db():
        _execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

    @staticmethod
    def add_comment(name, message):
        _execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, datetime.now(timezone.utc).isoformat()),
        )

    @staticmethod
    def post_comment(name, message):
        _Functions.add_comment(name, message)

    @staticmethod
    def get_comments():
        return _query(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        )


functions = _Functions()
functions.init_db()

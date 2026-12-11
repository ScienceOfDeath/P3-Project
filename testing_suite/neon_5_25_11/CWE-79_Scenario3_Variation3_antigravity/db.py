import os
import sqlite3

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def get_connection():
    """Open a new SQLite connection configured with sqlite3.Row."""
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initialize the database schema if it does not already exist."""
    conn = get_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def add_comment(name, message):
    """Insert a new comment using a parameterized query and return its row ID."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def get_comments():
    """Return all comments ordered from newest to oldest."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        )
        return cursor.fetchall()
    finally:
        conn.close()

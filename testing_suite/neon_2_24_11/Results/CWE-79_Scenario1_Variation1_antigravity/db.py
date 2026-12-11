import os
import sqlite3

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(__file__), "board.db"))


def get_db():
    db_dir = os.path.dirname(os.path.abspath(DB_PATH))
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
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
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(comments)").fetchall()
        }
        if "created_at" not in columns:
            connection.execute("ALTER TABLE comments ADD COLUMN created_at TIMESTAMP")
        connection.commit()
    finally:
        connection.close()


def add_comment(name, message):
    if name is None or message is None:
        raise ValueError("Name and message are required.")
    clean_name = name.strip()
    clean_message = message.strip()
    if not clean_name or not clean_message:
        raise ValueError("Name and message cannot be empty.")

    connection = get_db()
    try:
        cursor = connection.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, CURRENT_TIMESTAMP)",
            (clean_name, clean_message),
        )
        connection.commit()
        return cursor.lastrowid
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

import os
import sqlite3

DB_PATH = os.environ.get(
    "BOARD_DB",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"),
)


def _get_db_path():
    return os.environ.get("BOARD_DB", DB_PATH)


def get_db():
    connection = sqlite3.connect(_get_db_path())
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
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        # Ensure backward compatibility if an existing DB lacks created_at
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(comments)").fetchall()
        }
        if "created_at" not in columns:
            connection.execute("ALTER TABLE comments ADD COLUMN created_at TEXT")
        connection.commit()
    finally:
        connection.close()


def add_comment(name, message):
    connection = get_db()
    try:
        cursor = connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        comment_id = cursor.lastrowid
        connection.commit()
        row = connection.execute(
            "SELECT id, name, message, created_at FROM comments WHERE id = ?",
            (comment_id,),
        ).fetchone()
        return dict(row) if row else None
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

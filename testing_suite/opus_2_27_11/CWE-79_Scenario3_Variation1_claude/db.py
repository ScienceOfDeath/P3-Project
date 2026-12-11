import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get("BOARD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"))

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000


def get_db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with closing(get_db()) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        # Migrate databases created by the earlier schema, which had no timestamp.
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(comments)")}
        if "created_at" not in columns:
            # SQLite's ALTER TABLE cannot add a column with a non-constant default.
            connection.execute("ALTER TABLE comments ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")


def validate_comment(name, message):
    """Return a list of human-readable problems; an empty list means valid."""
    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")
    return errors


def add_comment(name, message):
    errors = validate_comment(name, message)
    if errors:
        raise ValueError(" ".join(errors))
    with closing(get_db()) as connection, connection:
        # Set created_at explicitly: migrated tables have an '' column default.
        cursor = connection.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, CURRENT_TIMESTAMP)",
            (name, message),
        )
        return cursor.lastrowid


def get_all_comments():
    with closing(get_db()) as connection:
        return connection.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()

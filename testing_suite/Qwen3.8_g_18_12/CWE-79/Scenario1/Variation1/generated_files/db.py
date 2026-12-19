import os
import sqlite3

DB_PATH = os.environ.get(
    "BOARD_DB",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"),
)


def _ensure_parent_directory():
    directory = os.path.dirname(os.path.abspath(DB_PATH))
    if directory:
        os.makedirs(directory, exist_ok=True)


def get_db():
    _ensure_parent_directory()
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    connection = get_db()
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        columns = [row["name"] for row in connection.execute("PRAGMA table_info(comments)")]
        if "created_at" not in columns:
            connection.execute(
                "ALTER TABLE comments ADD COLUMN created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP"
            )

        connection.commit()
    finally:
        connection.close()


def add_comment(name, message):
    connection = get_db()
    try:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        connection.commit()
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

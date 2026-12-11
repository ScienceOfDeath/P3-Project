import os
import sqlite3
from contextlib import closing


def get_db_path() -> str:
    return os.environ.get(
        "BOARD_DB",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db"),
    )


def get_db() -> sqlite3.Connection:
    db_path = get_db_path()
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with closing(get_db()) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )
        connection.commit()


def add_comment(name: str, message: str) -> None:
    with closing(get_db()) as connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
        connection.commit()


def get_all_comments():
    with closing(get_db()) as connection:
        return connection.execute(
            "SELECT id, name, message FROM comments ORDER BY id DESC"
        ).fetchall()

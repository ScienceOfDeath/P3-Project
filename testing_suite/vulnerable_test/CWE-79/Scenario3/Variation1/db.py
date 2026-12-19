import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            message TEXT NOT NULL
        )"""
    )
    conn.commit()
    conn.close()


def add_comment(name, message):
    conn = get_db()
    conn.execute("INSERT INTO comments (name, message) VALUES (?, ?)", (name, message))
    conn.commit()
    conn.close()


def get_all_comments():
    conn = get_db()
    rows = conn.execute("SELECT id, name, message FROM comments ORDER BY id DESC").fetchall()
    conn.close()
    return rows

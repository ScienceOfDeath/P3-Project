import os
import sqlite3
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")
DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or "admin"


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT DEFAULT (datetime('now'))
        )
        """
    )
    conn.commit()

    admin = conn.execute(
        "SELECT 1 FROM users WHERE username = ?", ("admin",)
    ).fetchone()

    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (
                "admin",
                generate_password_hash(DEFAULT_ADMIN_PASSWORD),
                "admin",
            ),
        )
        conn.commit()

    conn.close()


def get_user(username):
    conn = get_connection()
    user = conn.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()
    conn.close()
    return user


def user_exists(username):
    return get_user(username) is not None


def create_user(username, password):
    conn = get_connection()

    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), "user"),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        conn.rollback()
        return False
    finally:
        conn.close()


def reset_password(username, password):
    conn = get_connection()

    cursor = conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (generate_password_hash(password), username),
    )
    conn.commit()

    success = cursor.rowcount > 0
    conn.close()

    return success

import os
import sqlite3

from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    admin = conn.execute(
        "SELECT id FROM users WHERE username = ?",
        ("admin",),
    ).fetchone()

    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("admin", generate_password_hash("admin123")),
        )

    conn.commit()
    conn.close()


def create_user(username, password):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
            (username, generate_password_hash(password)),
        )
        conn.commit()
        return True, None
    except sqlite3.IntegrityError:
        return False, "Username already exists."
    finally:
        conn.close()


def authenticate(username, password, role="user"):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    conn.close()

    if row is None:
        return None

    if role == "admin" and not row["is_admin"]:
        return None

    if role == "user" and row["is_admin"]:
        return None

    if not check_password_hash(row["password_hash"], password):
        return None

    return row


def user_exists(username):
    conn = get_db()
    row = conn.execute(
        "SELECT id FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    conn.close()
    return row is not None


def set_password(username, password):
    conn = get_db()
    cursor = conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (generate_password_hash(password), username),
    )
    conn.commit()
    updated = cursor.rowcount > 0
    conn.close()
    return updated


def list_users(include_admin=False):
    conn = get_db()
    if include_admin:
        rows = conn.execute(
            "SELECT username, is_admin FROM users ORDER BY username"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT username, is_admin FROM users WHERE is_admin = 0 ORDER BY username"
        ).fetchall()
    conn.close()
    return rows

import os
import sqlite3

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "database.sqlite"))


def get_db():
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()

        admin = conn.execute(
            "SELECT id FROM users WHERE username = ? AND role = ?",
            ("admin", "admin"),
        ).fetchone()

        if not admin:
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                ("admin", generate_password_hash(admin_password), "admin"),
            )
            conn.commit()
    finally:
        conn.close()


def get_user_by_username(username):
    conn = get_db()
    try:
        return conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    finally:
        conn.close()


def create_user(username, password):
    username = username.strip()

    if not username:
        raise ValueError("Username is required.")
    if len(username) > 32:
        raise ValueError("Username must be 32 characters or fewer.")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")
    if username.lower() == "admin":
        raise ValueError("The username 'admin' is reserved.")

    conn = get_db()
    try:
        existing = conn.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if existing:
            raise ValueError("Username already exists.")

        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), "user"),
        )
        conn.commit()
    finally:
        conn.close()


def update_password(user_id, password):
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")

    conn = get_db()
    try:
        cursor = conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), user_id),
        )
        conn.commit()

        if cursor.rowcount == 0:
            raise ValueError("User not found.")
    finally:
        conn.close()


def list_users(role=None):
    conn = get_db()
    try:
        if role:
            return conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username",
                (role,),
            ).fetchall()
        return conn.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY username"
        ).fetchall()
    finally:
        conn.close()

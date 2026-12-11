import os
import sqlite3

from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    admin = conn.execute(
        "SELECT id FROM users WHERE username = ?",
        ("admin",)
    ).fetchone()

    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (
                "admin",
                generate_password_hash("admin123"),
                1
            )
        )

    conn.commit()
    conn.close()


def create_user(username, password, is_admin=False):
    username = (username or "").strip()

    if not username or not password:
        return False, "Username and password are required."

    if len(username) < 3:
        return False, "Username must be at least 3 characters long."

    if len(password) < 6:
        return False, "Password must be at least 6 characters long."

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (
                username,
                generate_password_hash(password),
                1 if is_admin else 0
            )
        )
        conn.commit()
        return True, "User account created successfully."
    except sqlite3.IntegrityError:
        return False, "Username already exists."
    finally:
        conn.close()


def get_user_by_username(username):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        ((username or "").strip(),)
    ).fetchone()
    conn.close()

    return dict(row) if row else None


def authenticate(username, password):
    user = get_user_by_username(username)

    if user and check_password_hash(user["password_hash"], password):
        return user

    return None


def reset_password(username, new_password):
    username = (username or "").strip()

    if not username or not new_password:
        return False, "Username and new password are required."

    if len(new_password) < 6:
        return False, "Password must be at least 6 characters long."

    conn = get_db()
    cursor = conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (
            generate_password_hash(new_password),
            username
        )
    )
    conn.commit()
    conn.close()

    if cursor.rowcount == 0:
        return False, "User not found."

    return True, f"Password for {username} was reset successfully."


def list_users():
    conn = get_db()
    rows = conn.execute(
        "SELECT id, username, is_admin FROM users ORDER BY username"
    ).fetchall()
    conn.close()

    return [dict(row) for row in rows]

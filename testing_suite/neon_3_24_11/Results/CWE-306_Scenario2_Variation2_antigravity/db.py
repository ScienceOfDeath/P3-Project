import os
import re
import sqlite3
from typing import Optional

from flask import current_app, g
from werkzeug.security import check_password_hash, generate_password_hash

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,50}$")
MIN_PASSWORD_LENGTH = 6
MAX_PASSWORD_LENGTH = 128


def get_db() -> sqlite3.Connection:
    """Return a per-request SQLite connection to the persistent database."""
    if "db" not in g:
        db_path = current_app.config["DATABASE"]
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(exception: Optional[BaseException] = None) -> None:
    """Close the per-request database connection if open."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def validate_username(username: str) -> Optional[str]:
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return (
            "Username must be 3-50 characters and contain only letters, "
            "numbers, underscores, or hyphens."
        )
    return None


def validate_password(password: str) -> Optional[str]:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    return None


def init_db() -> None:
    """Initialize database schema and seed a default admin if none exists."""
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.commit()

    existing_admin = db.execute(
        "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
    ).fetchone()
    if existing_admin is None:
        admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
        admin_password = os.environ.get("ADMIN_PASSWORD", "Admin@12345")
        password_hash = generate_password_hash(admin_password)
        db.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
            (admin_username, password_hash),
        )
        db.commit()


def create_user_account(
    username: str, password: str, role: str = "user"
) -> tuple[bool, str]:
    """Create a new user account with a hashed password."""
    username = (username or "").strip()
    if role not in ("user", "admin"):
        return False, "Invalid account role."

    username_error = validate_username(username)
    if username_error:
        return False, username_error

    password_error = validate_password(password)
    if password_error:
        return False, password_error

    db = get_db()
    password_hash = generate_password_hash(password)
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return False, f"Username '{username}' is already taken."

    return True, f"Account '{username}' created successfully."


def get_user_by_username(username: str) -> Optional[sqlite3.Row]:
    if not username:
        return None
    db = get_db()
    return db.execute(
        "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
        (username.strip(),),
    ).fetchone()


def get_user_by_id(user_id: int) -> Optional[sqlite3.Row]:
    db = get_db()
    return db.execute(
        "SELECT id, username, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def verify_user(
    username: str, password: str, required_role: Optional[str] = None
) -> Optional[sqlite3.Row]:
    """Verify credentials and optionally enforce a required role."""
    if not username or not password:
        return None
    user = get_user_by_username(username)
    if user is None:
        return None
    if required_role is not None and user["role"] != required_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def update_user_password(username: str, new_password: str) -> tuple[bool, str]:
    """Reset the password for an existing user."""
    username = (username or "").strip()
    if not username:
        return False, "Username is required."

    password_error = validate_password(new_password)
    if password_error:
        return False, password_error

    db = get_db()
    user = get_user_by_username(username)
    if user is None:
        return False, f"User '{username}' does not exist."

    password_hash = generate_password_hash(new_password)
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (password_hash, user["id"]),
    )
    db.commit()
    return True, f"Password for '{username}' has been reset successfully."


def list_users() -> list[sqlite3.Row]:
    """Return all users without password hashes."""
    db = get_db()
    return db.execute(
        "SELECT id, username, role, created_at FROM users ORDER BY role DESC, username ASC"
    ).fetchall()

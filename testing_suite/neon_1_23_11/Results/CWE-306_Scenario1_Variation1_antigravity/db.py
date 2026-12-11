import os
import secrets
import sqlite3
from typing import Optional

from flask import Flask, current_app, g
from werkzeug.security import check_password_hash, generate_password_hash

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection to the persistent database."""
    if "db" not in g:
        db_path = current_app.config["DATABASE_PATH"]
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        g.db = conn
    return g.db


def close_db(e=None) -> None:
    """Close the request-scoped database connection if open."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(app: Flask) -> None:
    """Initialize the persistent SQLite database schema and bootstrap an admin if none exists."""
    db_path = app.config["DATABASE_PATH"]
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA_SQL)
        db.commit()
        ensure_default_admin()


def ensure_default_admin() -> Optional[tuple[str, str]]:
    """Create a default admin account if no admin exists yet.

    Uses ADMIN_USERNAME (default 'admin') and ADMIN_PASSWORD environment variables.
    If ADMIN_PASSWORD is not set, generates a secure random password and prints it once.
    """
    db = get_db()
    existing_admin = db.execute(
        "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
    ).fetchone()
    if existing_admin is not None:
        return None

    admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    admin_password = os.environ.get("ADMIN_PASSWORD")
    generated = False
    if not admin_password:
        admin_password = secrets.token_urlsafe(12)
        generated = True

    create_user_record(admin_username, admin_password, role="admin")
    if generated and not current_app.config.get("TESTING"):
        print("=" * 60)
        print("Initial admin account created:")
        print(f"  Username: {admin_username}")
        print(f"  Password: {admin_password}")
        print("Set ADMIN_USERNAME / ADMIN_PASSWORD env vars to customize.")
        print("=" * 60)
    return admin_username, admin_password


def get_user_by_username(username: str) -> Optional[sqlite3.Row]:
    db = get_db()
    return db.execute(
        "SELECT id, username, password_hash, role, created_at, updated_at FROM users WHERE username = ?",
        (username,),
    ).fetchone()


def get_user_by_id(user_id: int) -> Optional[sqlite3.Row]:
    db = get_db()
    return db.execute(
        "SELECT id, username, password_hash, role, created_at, updated_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def get_all_users() -> list[sqlite3.Row]:
    db = get_db()
    return db.execute(
        "SELECT id, username, role, created_at, updated_at FROM users ORDER BY role ASC, username ASC"
    ).fetchall()


def create_user_record(username: str, password: str, role: str = "user") -> int:
    """Insert a new user with a securely hashed password. Raises sqlite3.IntegrityError on duplicate username."""
    if role not in ("user", "admin"):
        raise ValueError("Invalid role; must be 'user' or 'admin'.")
    db = get_db()
    password_hash = generate_password_hash(password)
    cursor = db.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, password_hash, role),
    )
    db.commit()
    return cursor.lastrowid


def update_user_password(username: str, new_password: str) -> bool:
    """Update the password hash for an existing user. Returns True if a user was updated."""
    db = get_db()
    password_hash = generate_password_hash(new_password)
    cursor = db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE username = ?",
        (password_hash, username),
    )
    db.commit()
    return cursor.rowcount > 0


def verify_user_credentials(username: str, password: str) -> Optional[sqlite3.Row]:
    """Verify username and password against stored hash. Returns user row on success, else None."""
    user = get_user_by_username(username)
    if user is None:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user

import os
import secrets
import sqlite3
from typing import Any

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Open a persistent SQLite database connection."""
    path = db_path or DEFAULT_DB_PATH
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: str | None = None) -> None:
    """Create database tables if they do not already exist."""
    conn = get_connection(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
                session_version INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def create_user(
    username: str,
    password: str,
    role: str = "user",
    db_path: str | None = None,
) -> int:
    """Insert a new user with a hashed password and return the new user ID."""
    if role not in ("user", "admin"):
        raise ValueError("Invalid role")
    password_hash = generate_password_hash(password)
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            """
            INSERT INTO users (username, password_hash, role)
            VALUES (?, ?, ?)
            """,
            (username, password_hash, role),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def get_user_by_username(
    username: str, db_path: str | None = None
) -> dict[str, Any] | None:
    """Fetch a user record by username."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT id, username, password_hash, role, session_version, created_at, updated_at
            FROM users
            WHERE username = ?
            """,
            (username,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_id(
    user_id: int, db_path: str | None = None
) -> dict[str, Any] | None:
    """Fetch a user record by primary key ID."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT id, username, password_hash, role, session_version, created_at, updated_at
            FROM users
            WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_users_by_role(
    role: str = "user", db_path: str | None = None
) -> list[dict[str, Any]]:
    """Return non-sensitive details of all users with the specified role."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, username, role, created_at, updated_at
            FROM users
            WHERE role = ?
            ORDER BY username ASC
            """,
            (role,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def update_user_password(
    username: str,
    new_password: str,
    role: str = "user",
    db_path: str | None = None,
) -> bool:
    """Reset a user's password and increment session_version to invalidate old sessions."""
    password_hash = generate_password_hash(new_password)
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            """
            UPDATE users
            SET password_hash = ?,
                session_version = session_version + 1,
                updated_at = CURRENT_TIMESTAMP
            WHERE username = ? AND role = ?
            """,
            (password_hash, username, role),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def has_admin(db_path: str | None = None) -> bool:
    """Return True if at least one admin account exists."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def ensure_default_admin(db_path: str | None = None) -> tuple[str, str] | None:
    """
    Create an initial admin account if none exists.
    Uses ADMIN_USERNAME / ADMIN_PASSWORD environment variables when provided,
    otherwise generates a random password and returns (username, password).
    """
    if has_admin(db_path):
        return None

    admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    env_password = os.environ.get("ADMIN_PASSWORD")
    generated = False
    if env_password:
        admin_password = env_password
    else:
        admin_password = secrets.token_urlsafe(12)
        generated = True

    try:
        create_user(admin_username, admin_password, role="admin", db_path=db_path)
    except sqlite3.IntegrityError:
        return None

    if generated:
        return (admin_username, admin_password)
    return None

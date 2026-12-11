import os
import sqlite3
from typing import Any, Optional

from werkzeug.security import check_password_hash, generate_password_hash


def get_db_connection(db_path: str) -> sqlite3.Connection:
    """Open a connection to the persistent SQLite database."""
    parent_dir = os.path.dirname(os.path.abspath(db_path))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: str) -> None:
    """Initialize database schema and seed a default admin account if none exists."""
    conn = get_db_connection(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
                session_version INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.commit()

        admin_exists = conn.execute(
            "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if not admin_exists:
            default_admin_user = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
            default_admin_pass = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (?, ?, 'admin')
                """,
                (default_admin_user, generate_password_hash(default_admin_pass)),
            )
            conn.commit()
    finally:
        conn.close()


def get_user_by_id(db_path: str, user_id: int) -> Optional[dict[str, Any]]:
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id, username, password_hash, role, session_version, created_at, updated_at "
            "FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_username(db_path: str, username: str) -> Optional[dict[str, Any]]:
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id, username, password_hash, role, session_version, created_at, updated_at "
            "FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_users(db_path: str) -> list[dict[str, Any]]:
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT id, username, role, created_at, updated_at "
            "FROM users ORDER BY role ASC, username ASC"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def create_user_account(
    db_path: str, username: str, password: str, role: str = "user"
) -> tuple[bool, str]:
    """Create a new user with a securely hashed password."""
    if role not in ("user", "admin"):
        return False, "Invalid role specified."

    password_hash = generate_password_hash(password)
    conn = get_db_connection(db_path)
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )
        conn.commit()
        return True, f"User '{username}' created successfully."
    except sqlite3.IntegrityError:
        return False, f"Username '{username}' already exists."
    finally:
        conn.close()


def verify_user_credentials(
    db_path: str, username: str, password: str, require_admin: bool = False
) -> Optional[dict[str, Any]]:
    """Verify username and password against stored hash."""
    user = get_user_by_username(db_path, username)
    if not user:
        return None
    if require_admin and user["role"] != "admin":
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def update_user_password(
    db_path: str, username: str, new_password: str
) -> tuple[bool, str]:
    """Reset a user's password and bump session_version to invalidate old sessions."""
    password_hash = generate_password_hash(new_password)
    conn = get_db_connection(db_path)
    try:
        cursor = conn.execute(
            """
            UPDATE users
            SET password_hash = ?,
                session_version = session_version + 1,
                updated_at = CURRENT_TIMESTAMP
            WHERE username = ?
            """,
            (password_hash, username),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return False, f"User '{username}' not found."
        return True, f"Password for '{username}' has been reset."
    finally:
        conn.close()

from contextlib import contextmanager
import os
import sqlite3
from typing import Iterator, Optional

from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db_path(db_path: Optional[str] = None) -> str:
    """Resolve the persistent SQLite database file path."""
    if db_path:
        return db_path
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


@contextmanager
def get_connection(db_path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    """Open and reliably close a connection to the persistent SQLite database."""
    path = get_db_path(db_path)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
    finally:
        conn.close()


def init_db(
    db_path: Optional[str] = None,
    default_admin_username: Optional[str] = None,
    default_admin_password: Optional[str] = None,
) -> None:
    """Initialize database tables and seed a default admin if no admin exists."""
    admin_user = (
        default_admin_username
        if default_admin_username is not None
        else os.environ.get("ADMIN_USERNAME", "admin")
    )
    admin_pass = (
        default_admin_password
        if default_admin_password is not None
        else os.environ.get("ADMIN_PASSWORD", "admin123")
    )

    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Ensure at least one admin account exists on first startup
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE is_admin = 1 LIMIT 1"
        ).fetchone()
        if existing_admin is None and admin_user and admin_pass:
            existing_user = conn.execute(
                "SELECT id FROM users WHERE username = ?", (admin_user,)
            ).fetchone()
            if existing_user is None:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                    (admin_user, generate_password_hash(admin_pass)),
                )
        conn.commit()


def get_user_by_username(username: str, db_path: Optional[str] = None) -> Optional[sqlite3.Row]:
    """Fetch a single user record by username."""
    with get_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, is_admin, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()


def get_user_by_id(user_id: int, db_path: Optional[str] = None) -> Optional[sqlite3.Row]:
    """Fetch a single user record by primary key ID."""
    with get_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, is_admin, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()


def list_users(db_path: Optional[str] = None) -> list[sqlite3.Row]:
    """Return all users ordered by ID."""
    with get_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, is_admin, created_at FROM users ORDER BY id ASC"
        ).fetchall()


def verify_credentials(
    username: str, password: str, db_path: Optional[str] = None
) -> Optional[sqlite3.Row]:
    """Validate username and password; return user row if valid, else None."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def create_user(
    username: str,
    password: str,
    is_admin: bool = False,
    db_path: Optional[str] = None,
) -> tuple[bool, str]:
    """Create a new user account. Returns (success, message)."""
    password_hash = generate_password_hash(password)
    try:
        with get_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                (username, password_hash, 1 if is_admin else 0),
            )
            conn.commit()
        return True, f"User '{username}' created successfully."
    except sqlite3.IntegrityError:
        return False, f"Username '{username}' already exists."


def reset_user_password(
    username: str, new_password: str, db_path: Optional[str] = None
) -> tuple[bool, str]:
    """Update an existing user's password. Returns (success, message)."""
    password_hash = generate_password_hash(new_password)
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?",
            (password_hash, username),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return False, f"User '{username}' was not found."
    return True, f"Password for '{username}' has been reset successfully."

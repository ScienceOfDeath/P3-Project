from contextlib import contextmanager
import os
import sqlite3
from typing import Iterator, Optional

from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db_path() -> str:
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


@contextmanager
def get_connection(db_path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    path = db_path or get_db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Optional[str] = None) -> None:
    """Create tables if they do not exist and ensure a default admin exists."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Seed a default admin account if no admin exists yet
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin")
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )
        conn.commit()


def create_user(username: str, password: str, role: str = "user", db_path: Optional[str] = None) -> bool:
    """Insert a new user with a hashed password. Returns False if username already exists."""
    password_hash = generate_password_hash(password)
    try:
        with get_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, password_hash, role),
            )
            conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def get_user_by_username(username: str, db_path: Optional[str] = None) -> Optional[sqlite3.Row]:
    with get_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()


def verify_user(username: str, password: str, role: Optional[str] = None, db_path: Optional[str] = None) -> Optional[sqlite3.Row]:
    """Verify credentials and optional role. Returns the user row if valid, else None."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return None
    if role is not None and user["role"] != role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def update_user_password(username: str, new_password: str, db_path: Optional[str] = None) -> bool:
    """Update a user's password hash. Returns True if a user row was updated."""
    new_hash = generate_password_hash(new_password)
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ? AND role = 'user'",
            (new_hash, username),
        )
        conn.commit()
        return cursor.rowcount > 0


def list_users(role: Optional[str] = None, db_path: Optional[str] = None) -> list[sqlite3.Row]:
    """List registered users, optionally filtered by role."""
    with get_connection(db_path) as conn:
        if role is not None:
            return conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY created_at DESC",
                (role,),
            ).fetchall()
        return conn.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY created_at DESC"
        ).fetchall()

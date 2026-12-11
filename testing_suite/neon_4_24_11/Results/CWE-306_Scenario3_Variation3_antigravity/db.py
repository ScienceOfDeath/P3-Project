from contextlib import contextmanager
import os
import sqlite3
from typing import Iterator, Optional

from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "database.db")


def get_db_path() -> str:
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


@contextmanager
def get_connection(db_path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    path = db_path or get_db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize the persistent SQLite database schema."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def ensure_admin_exists(
    admin_username: str,
    admin_password: str,
    db_path: Optional[str] = None,
) -> bool:
    """Create an initial admin account if no admin exists. Returns True if created."""
    with get_connection(db_path) as conn:
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is not None:
            return False

        password_hash = generate_password_hash(admin_password)
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
            (admin_username, password_hash),
        )
        conn.commit()
        return True


def create_user_account(
    username: str,
    password: str,
    role: str = "user",
    db_path: Optional[str] = None,
) -> tuple[bool, Optional[str]]:
    """Create a new user account. Returns (success, error_message)."""
    password_hash = generate_password_hash(password)
    try:
        with get_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, password_hash, role),
            )
            conn.commit()
        return True, None
    except sqlite3.IntegrityError:
        return False, "Username already exists."


def get_user_by_username(
    username: str,
    db_path: Optional[str] = None,
) -> Optional[sqlite3.Row]:
    with get_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()


def get_user_by_id(
    user_id: int,
    db_path: Optional[str] = None,
) -> Optional[sqlite3.Row]:
    with get_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()


def authenticate_user(
    username: str,
    password: str,
    required_role: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Optional[sqlite3.Row]:
    """Verify credentials and optional role. Returns the user row or None."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    if required_role is not None and user["role"] != required_role:
        return None
    return user


def list_users(
    role: Optional[str] = None,
    db_path: Optional[str] = None,
) -> list[sqlite3.Row]:
    with get_connection(db_path) as conn:
        if role is not None:
            return conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username ASC",
                (role,),
            ).fetchall()
        return conn.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY role ASC, username ASC"
        ).fetchall()


def reset_user_password(
    username: str,
    new_password: str,
    allow_admin_reset: bool = False,
    db_path: Optional[str] = None,
) -> tuple[bool, Optional[str]]:
    """Reset a user's password. Returns (success, error_message)."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return False, f"User '{username}' not found."
    if not allow_admin_reset and user["role"] == "admin":
        return False, "Admin passwords cannot be reset from the user reset panel."

    new_hash = generate_password_hash(new_password)
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (new_hash, user["id"]),
        )
        conn.commit()
    return True, None

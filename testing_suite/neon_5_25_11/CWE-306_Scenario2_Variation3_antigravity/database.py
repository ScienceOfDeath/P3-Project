import os
import sqlite3
from contextlib import contextmanager
from typing import Optional

from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "database.db")


@contextmanager
def get_db_connection(db_path: str = DEFAULT_DB_PATH):
    """Open a persistent SQLite database connection with Row factory."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(
    db_path: str = DEFAULT_DB_PATH,
    admin_username: str = "admin",
    admin_password: str = "admin123",
) -> None:
    """Initialize the persistent SQLite schema and seed a default admin if none exists."""
    db_dir = os.path.dirname(os.path.abspath(db_path))
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    with get_db_connection(db_path) as conn:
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

        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()

        if existing_admin is None:
            conn.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (?, ?, 'admin')
                """,
                (admin_username, generate_password_hash(admin_password)),
            )


def get_user_by_username(db_path: str, username: str) -> Optional[sqlite3.Row]:
    with get_db_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()


def get_user_by_id(db_path: str, user_id: int) -> Optional[sqlite3.Row]:
    with get_db_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()


def create_user(
    db_path: str, username: str, password: str, role: str = "user"
) -> int:
    """Create a new user in the persistent database. Raises sqlite3.IntegrityError on duplicate username."""
    password_hash = generate_password_hash(password)
    with get_db_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO users (username, password_hash, role)
            VALUES (?, ?, ?)
            """,
            (username, password_hash, role),
        )
        return int(cursor.lastrowid)


def verify_user(
    db_path: str,
    username: str,
    password: str,
    required_role: Optional[str] = None,
) -> Optional[sqlite3.Row]:
    """Verify username and password, optionally enforcing a specific role."""
    user = get_user_by_username(db_path, username)
    if user is None:
        return None
    if required_role is not None and user["role"] != required_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def reset_user_password(db_path: str, username: str, new_password: str) -> bool:
    """Reset the password for an existing user. Returns True if updated, False if user not found."""
    new_hash = generate_password_hash(new_password)
    with get_db_connection(db_path) as conn:
        cursor = conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?",
            (new_hash, username),
        )
        return cursor.rowcount > 0


def list_users(db_path: str, role: Optional[str] = None) -> list[sqlite3.Row]:
    """List users without exposing password hashes."""
    with get_db_connection(db_path) as conn:
        if role is not None:
            return conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY id ASC",
                (role,),
            ).fetchall()
        return conn.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY id ASC"
        ).fetchall()

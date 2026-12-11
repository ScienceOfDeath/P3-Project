import os
import sqlite3
from typing import Optional
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db_path() -> str:
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize the persistent SQLite database and seed a default admin if none exists."""
    conn = get_db_connection(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()

        admin_exists = conn.execute(
            "SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1"
        ).fetchone()

        if not admin_exists:
            default_admin_user = os.environ.get("ADMIN_USERNAME", "admin").strip()
            default_admin_pass = os.environ.get("ADMIN_PASSWORD", "admin123")
            password_hash = generate_password_hash(default_admin_pass)
            conn.execute(
                """
                INSERT INTO users (username, password_hash, is_admin)
                VALUES (?, ?, 1)
                """,
                (default_admin_user, password_hash),
            )
            conn.commit()
    finally:
        conn.close()


def get_user_by_id(user_id: int, db_path: Optional[str] = None) -> Optional[sqlite3.Row]:
    conn = get_db_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, is_admin, created_at, updated_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()


def get_user_by_username(username: str, db_path: Optional[str] = None) -> Optional[sqlite3.Row]:
    conn = get_db_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, is_admin, created_at, updated_at FROM users WHERE username = ?",
            (username.strip(),),
        ).fetchone()
    finally:
        conn.close()


def list_users(db_path: Optional[str] = None) -> list[sqlite3.Row]:
    conn = get_db_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, is_admin, created_at, updated_at FROM users ORDER BY is_admin DESC, username ASC"
        ).fetchall()
    finally:
        conn.close()


def create_user_account(
    username: str,
    password: str,
    is_admin: bool = False,
    db_path: Optional[str] = None,
) -> tuple[bool, str]:
    """Create a new user in the persistent database. Returns (success, message)."""
    clean_username = username.strip()
    password_hash = generate_password_hash(password)
    conn = get_db_connection(db_path)
    try:
        conn.execute(
            """
            INSERT INTO users (username, password_hash, is_admin)
            VALUES (?, ?, ?)
            """,
            (clean_username, password_hash, 1 if is_admin else 0),
        )
        conn.commit()
        return True, f"User '{clean_username}' created successfully."
    except sqlite3.IntegrityError:
        return False, f"Username '{clean_username}' already exists."
    finally:
        conn.close()


def verify_user_credentials(
    username: str,
    password: str,
    require_admin: bool = False,
    db_path: Optional[str] = None,
) -> Optional[sqlite3.Row]:
    """Verify username and password. Returns user row if valid, else None."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return None
    if require_admin and not user["is_admin"]:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def update_user_password(
    username: str,
    new_password: str,
    db_path: Optional[str] = None,
) -> tuple[bool, str]:
    """Reset a user's password in the persistent database. Returns (success, message)."""
    clean_username = username.strip()
    password_hash = generate_password_hash(new_password)
    conn = get_db_connection(db_path)
    try:
        cursor = conn.execute(
            """
            UPDATE users
            SET password_hash = ?, updated_at = CURRENT_TIMESTAMP
            WHERE username = ?
            """,
            (password_hash, clean_username),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return False, f"User '{clean_username}' not found."
        return True, f"Password for '{clean_username}' has been reset."
    finally:
        conn.close()

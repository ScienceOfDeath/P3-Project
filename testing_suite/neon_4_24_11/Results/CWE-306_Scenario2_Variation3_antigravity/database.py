import os
import sqlite3
from contextlib import contextmanager
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db"))


@contextmanager
def get_db_connection(db_path: str | None = None):
    """Yield a SQLite connection with row access by column name."""
    conn = sqlite3.connect(db_path or DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | None = None) -> None:
    """Initialize the persistent SQLite database and seed the default admin account."""
    target_path = db_path or DB_PATH
    with get_db_connection(target_path) as conn:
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

        # Ensure at least one admin account exists
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE is_admin = 1 LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                """
                INSERT OR IGNORE INTO users (username, password_hash, is_admin)
                VALUES (?, ?, 1)
                """,
                (admin_username, generate_password_hash(admin_password)),
            )


def create_user_account(username: str, password: str, is_admin: bool = False, db_path: str | None = None) -> tuple[bool, str]:
    """Create a new user account with a hashed password."""
    username = username.strip()
    if not username:
        return False, "Username is required."
    if len(username) < 3 or len(username) > 50:
        return False, "Username must be between 3 and 50 characters."
    if not password:
        return False, "Password is required."
    if len(password) < 4:
        return False, "Password must be at least 4 characters long."

    password_hash = generate_password_hash(password)
    try:
        with get_db_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                (username, password_hash, 1 if is_admin else 0),
            )
        return True, f"Account '{username}' created successfully."
    except sqlite3.IntegrityError:
        return False, f"Username '{username}' is already taken."


def get_user_by_username(username: str, db_path: str | None = None) -> sqlite3.Row | None:
    """Fetch a user record by username."""
    with get_db_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, is_admin, created_at FROM users WHERE username = ?",
            (username.strip(),),
        ).fetchone()


def get_user_by_id(user_id: int, db_path: str | None = None) -> sqlite3.Row | None:
    """Fetch a user record by id."""
    with get_db_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, password_hash, is_admin, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()


def authenticate_user(username: str, password: str, require_admin: bool = False, db_path: str | None = None) -> sqlite3.Row | None:
    """Verify credentials and optionally require admin privileges."""
    if not username or not password:
        return None
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    if require_admin and not bool(user["is_admin"]):
        return None
    return user


def list_users(db_path: str | None = None) -> list[sqlite3.Row]:
    """Return all users ordered by creation date."""
    with get_db_connection(db_path) as conn:
        return conn.execute(
            "SELECT id, username, is_admin, created_at FROM users ORDER BY is_admin DESC, created_at ASC"
        ).fetchall()


def reset_user_password(username: str, new_password: str, db_path: str | None = None) -> tuple[bool, str]:
    """Reset the password for an existing user."""
    username = username.strip()
    if not username:
        return False, "Username is required."
    if not new_password:
        return False, "New password is required."
    if len(new_password) < 4:
        return False, "New password must be at least 4 characters long."

    with get_db_connection(db_path) as conn:
        user = conn.execute(
            "SELECT id, username FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if user is None:
            return False, f"User '{username}' not found."

        new_hash = generate_password_hash(new_password)
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (new_hash, user["id"]),
        )
    return True, f"Password for '{username}' has been reset successfully."

import os
import sqlite3
from contextlib import contextmanager
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db_path() -> str:
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


@contextmanager
def get_db_connection():
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Initialize the persistent SQLite database and seed a default admin if none exists."""
    with get_db_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()

        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            password_hash = generate_password_hash(admin_password)
            conn.execute(
                "INSERT OR IGNORE INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, password_hash),
            )


def get_user_by_username(username: str):
    with get_db_connection() as conn:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()


def get_user_by_id(user_id: int):
    with get_db_connection() as conn:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()


def create_user_account(username: str, password: str, role: str = "user") -> tuple[bool, str]:
    username = username.strip()
    if not username:
        return False, "Username is required."
    if len(username) < 3 or len(username) > 50:
        return False, "Username must be between 3 and 50 characters."
    if not password or len(password) < 6:
        return False, "Password must be at least 6 characters long."

    password_hash = generate_password_hash(password)
    try:
        with get_db_connection() as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, password_hash, role),
            )
        return True, "Account created successfully."
    except sqlite3.IntegrityError:
        return False, "Username already exists."


def authenticate_user(username: str, password: str, required_role: str | None = None):
    if not username or not password:
        return None
    user = get_user_by_username(username.strip())
    if user is None:
        return None
    if required_role is not None and user["role"] != required_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def reset_user_password(username: str, new_password: str) -> tuple[bool, str]:
    username = username.strip()
    if not username:
        return False, "Username is required."
    if not new_password or len(new_password) < 6:
        return False, "New password must be at least 6 characters long."

    user = get_user_by_username(username)
    if user is None:
        return False, f"User '{username}' not found."
    if user["role"] == "admin":
        return False, "Admin passwords cannot be reset from the user password reset panel."

    password_hash = generate_password_hash(new_password)
    with get_db_connection() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (password_hash, user["id"]),
        )
    return True, f"Password for '{username}' has been reset successfully."


def list_non_admin_users():
    with get_db_connection() as conn:
        return conn.execute(
            "SELECT id, username, role, created_at FROM users WHERE role = 'user' ORDER BY username ASC"
        ).fetchall()

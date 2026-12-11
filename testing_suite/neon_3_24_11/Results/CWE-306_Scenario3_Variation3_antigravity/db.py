import os
import sqlite3
from contextlib import contextmanager
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "users.db")


def get_db_path(db_path=None):
    if db_path:
        return db_path
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


@contextmanager
def get_connection(db_path=None):
    conn = sqlite3.connect(get_db_path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path=None):
    """Initialize the persistent SQLite database and seed the default admin account."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")

        existing_admin = conn.execute(
            "SELECT id FROM users WHERE username = ?", (admin_username,)
        ).fetchone()
        if existing_admin is None:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )


def create_user_account(username, password, role="user", db_path=None):
    """Create a new user account. Returns (success: bool, message: str)."""
    username = (username or "").strip()
    if not username or not password:
        return False, "Username and password are required."
    if len(username) < 3 or len(username) > 64:
        return False, "Username must be between 3 and 64 characters."
    if len(password) < 6:
        return False, "Password must be at least 6 characters long."
    if role not in ("user", "admin"):
        return False, "Invalid role."

    password_hash = generate_password_hash(password)
    try:
        with get_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, password_hash, role),
            )
        return True, "Account created successfully."
    except sqlite3.IntegrityError:
        return False, "Username already exists."


def authenticate_user(username, password, required_role=None, db_path=None):
    """Verify credentials and optional role. Returns user dict or None."""
    username = (username or "").strip()
    if not username or not password:
        return None

    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ?",
            (username,),
        ).fetchone()

    if row is None:
        return None
    if not check_password_hash(row["password_hash"], password):
        return None
    if required_role and row["role"] != required_role:
        return None

    return {"id": row["id"], "username": row["username"], "role": row["role"]}


def get_user_by_id(user_id, db_path=None):
    if user_id is None:
        return None
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, username, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def list_users(role="user", db_path=None):
    """Return a list of users, optionally filtered by role."""
    with get_connection(db_path) as conn:
        if role:
            rows = conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username",
                (role,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, username, role, created_at FROM users ORDER BY role, username"
            ).fetchall()
    return [dict(row) for row in rows]


def reset_user_password(username, new_password, db_path=None):
    """Reset a regular user's password. Returns (success: bool, message: str)."""
    username = (username or "").strip()
    if not username or not new_password:
        return False, "Username and new password are required."
    if len(new_password) < 6:
        return False, "New password must be at least 6 characters long."

    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, role FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row is None:
            return False, f"User '{username}' not found."
        if row["role"] != "user":
            return False, "Admin passwords cannot be reset from this panel."

        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), row["id"]),
        )
    return True, f"Password for '{username}' has been reset successfully."

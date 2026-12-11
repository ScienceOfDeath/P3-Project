import os
import sqlite3
from contextlib import contextmanager
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


@contextmanager
def get_db_connection(db_path=None):
    """Context manager for a persistent SQLite database connection."""
    path = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(path)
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
    """Initialize the persistent database schema and seed a default admin if needed."""
    with get_db_connection(db_path) as conn:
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

        # Ensure at least one admin account exists
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()

        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin")
            admin_password = os.environ.get("ADMIN_PASSWORD", "Admin123!")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )


def create_user_account(username, password, role="user", db_path=None):
    """Create a new user in the persistent database. Returns (success, error_message)."""
    password_hash = generate_password_hash(password)
    try:
        with get_db_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, password_hash, role),
            )
        return True, None
    except sqlite3.IntegrityError:
        return False, "Username already exists."


def get_user_by_username(username, db_path=None):
    """Fetch a user record by username."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    return dict(row) if row else None


def get_user_by_id(user_id, db_path=None):
    """Fetch a user record by ID."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, username, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def verify_user(username, password, required_role=None, db_path=None):
    """Verify credentials and optional role. Returns user dict (without hash) or None."""
    user = get_user_by_username(username, db_path=db_path)
    if not user:
        return None
    if required_role and user["role"] != required_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "created_at": user["created_at"],
    }


def update_user_password(username, new_password, db_path=None):
    """Reset a regular user's password. Returns (success, error_message)."""
    user = get_user_by_username(username, db_path=db_path)
    if not user:
        return False, f"User '{username}' does not exist."
    if user["role"] == "admin":
        return False, "Cannot reset an admin account password from this panel."

    new_hash = generate_password_hash(new_password)
    with get_db_connection(db_path) as conn:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (new_hash, user["id"]),
        )
    return True, None


def list_users(role=None, db_path=None):
    """List users (excluding password hashes), optionally filtered by role."""
    with get_db_connection(db_path) as conn:
        if role:
            rows = conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY created_at DESC",
                (role,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, username, role, created_at FROM users ORDER BY created_at DESC"
            ).fetchall()
    return [dict(row) for row in rows]

import os
import sqlite3
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db"))


def get_db_connection(db_path=None):
    """Open a connection to the persistent SQLite database."""
    path = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path=None):
    """Create tables if they do not exist and seed a default admin account."""
    conn = get_db_connection(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'admin')) DEFAULT 'user',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()

        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()

        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )
            conn.commit()
    finally:
        conn.close()


def create_user(username, password, role="user", db_path=None):
    """Create a new user with a hashed password. Returns (success, error_message)."""
    conn = get_db_connection(db_path)
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), role),
        )
        conn.commit()
        return True, None
    except sqlite3.IntegrityError:
        return False, "Username already exists."
    finally:
        conn.close()


def get_user_by_username(username, db_path=None):
    """Fetch a user row by username."""
    conn = get_db_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    finally:
        conn.close()


def verify_user_credentials(username, password, role, db_path=None):
    """Verify username, password, and expected role. Returns user row or None."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None or user["role"] != role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def reset_user_password(username, new_password, db_path=None):
    """Reset the password for an existing regular user. Returns (success, error_message)."""
    conn = get_db_connection(db_path)
    try:
        user = conn.execute(
            "SELECT id, role FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if user is None:
            return False, f"User '{username}' does not exist."
        if user["role"] != "user":
            return False, "Cannot reset an admin password from this panel."

        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), user["id"]),
        )
        conn.commit()
        return True, None
    finally:
        conn.close()


def list_regular_users(db_path=None):
    """Return all regular user accounts ordered by username."""
    conn = get_db_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, created_at FROM users WHERE role = 'user' ORDER BY username ASC"
        ).fetchall()
    finally:
        conn.close()

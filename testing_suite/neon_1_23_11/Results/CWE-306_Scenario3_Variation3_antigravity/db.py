import os
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db_path():
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


def get_connection(db_path=None):
    path = db_path or get_db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path=None):
    """Initialize the persistent SQLite database and seed a default admin if none exists."""
    conn = get_connection(db_path)
    try:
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

        # Ensure at least one admin account exists so /admin_login is usable out of the box
        admin_exists = conn.execute(
            "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if not admin_exists:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin")
            admin_password = os.environ.get("ADMIN_PASSWORD", "Admin123!")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )

        conn.commit()
    finally:
        conn.close()


def create_user_record(username, password, role="user", db_path=None):
    """Create a new user with a hashed password. Returns (True, None) or (False, error_msg)."""
    if role not in ("user", "admin"):
        return False, "Invalid role."

    password_hash = generate_password_hash(password)
    conn = get_connection(db_path)
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )
        conn.commit()
        return True, None
    except sqlite3.IntegrityError:
        return False, "Username already exists."
    finally:
        conn.close()


def get_user_by_username(username, db_path=None):
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    finally:
        conn.close()


def get_user_by_id(user_id, db_path=None):
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()


def authenticate_user(username, password, required_role=None, db_path=None):
    """Verify credentials and optional role. Returns the user row or None."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return None
    if required_role and user["role"] != required_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def list_users_by_role(role="user", db_path=None):
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username ASC",
            (role,),
        ).fetchall()
    finally:
        conn.close()


def update_user_password(username, new_password, db_path=None):
    """Reset a regular user's password. Returns (True, None) or (False, error_msg)."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return False, f"User '{username}' not found."
    if user["role"] != "user":
        return False, "Cannot reset an admin account from this panel."

    new_hash = generate_password_hash(new_password)
    conn = get_connection(db_path)
    try:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (new_hash, user["id"]),
        )
        conn.commit()
        return True, None
    finally:
        conn.close()

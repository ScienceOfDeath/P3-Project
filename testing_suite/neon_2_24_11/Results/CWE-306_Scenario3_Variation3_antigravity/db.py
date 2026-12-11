import os
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db_path() -> str:
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str | None = None) -> None:
    """Initialize the persistent SQLite database and seed the default admin account."""
    conn = get_connection(db_path)
    try:
        with conn:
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
    finally:
        conn.close()


def create_user(username: str, password: str, role: str = "user", db_path: str | None = None) -> tuple[bool, str]:
    """Create a new user with a securely hashed password."""
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, generate_password_hash(password), role),
            )
        return True, "Account created successfully."
    except sqlite3.IntegrityError:
        return False, "Username already exists."
    finally:
        conn.close()


def get_user_by_username(username: str, db_path: str | None = None) -> sqlite3.Row | None:
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    finally:
        conn.close()


def verify_credentials(username: str, password: str, required_role: str | None = None, db_path: str | None = None) -> sqlite3.Row | None:
    """Verify username and password (and optionally role). Returns user row on success."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return None
    if required_role is not None and user["role"] != required_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def reset_user_password(username: str, new_password: str, db_path: str | None = None) -> tuple[bool, str]:
    """Reset the password for a non-admin user account."""
    conn = get_connection(db_path)
    try:
        user = conn.execute(
            "SELECT id, role FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if user is None:
            return False, f"User '{username}' not found."
        if user["role"] == "admin":
            return False, "Admin passwords cannot be reset from this panel."
        with conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), user["id"]),
            )
        return True, f"Password for '{username}' has been reset successfully."
    finally:
        conn.close()


def list_users(role: str | None = None, db_path: str | None = None) -> list[sqlite3.Row]:
    """List accounts (optionally filtered by role)."""
    conn = get_connection(db_path)
    try:
        if role:
            return conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username ASC",
                (role,),
            ).fetchall()
        return conn.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY role ASC, username ASC"
        ).fetchall()
    finally:
        conn.close()

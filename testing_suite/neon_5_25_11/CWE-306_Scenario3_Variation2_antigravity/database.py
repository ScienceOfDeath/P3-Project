import os
import sqlite3
from flask import current_app, g
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db"))


def get_db() -> sqlite3.Connection:
    """Return a per-request SQLite database connection."""
    if "db" not in g:
        db_path = current_app.config.get("DATABASE", DEFAULT_DB_PATH)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exception=None) -> None:
    """Close the per-request database connection if open."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(
    db_path: str | None = None,
    admin_username: str | None = None,
    admin_password: str | None = None,
) -> None:
    """Initialize the persistent SQLite database schema and seed a default admin if needed."""
    path = db_path or DEFAULT_DB_PATH
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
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

        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()

        if existing_admin is None:
            default_admin_user = admin_username or os.environ.get("ADMIN_USERNAME", "admin")
            default_admin_pass = admin_password or os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (default_admin_user, generate_password_hash(default_admin_pass)),
            )

        conn.commit()
    finally:
        conn.close()


def get_user_by_username(username: str) -> sqlite3.Row | None:
    db = get_db()
    return db.execute(
        "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
        (username,),
    ).fetchone()


def get_user_by_id(user_id: int) -> sqlite3.Row | None:
    db = get_db()
    return db.execute(
        "SELECT id, username, password_hash, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def create_user_account(username: str, password: str, role: str = "user") -> tuple[bool, str | None]:
    """Create a new user account with a securely hashed password."""
    db = get_db()
    password_hash = generate_password_hash(password)
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )
        db.commit()
        return True, None
    except sqlite3.IntegrityError:
        return False, f"Username '{username}' is already taken."


def verify_user_credentials(
    username: str, password: str, required_role: str | None = None
) -> sqlite3.Row | None:
    """Verify username and password, optionally enforcing a specific role."""
    user = get_user_by_username(username)
    if user is None:
        return None
    if required_role is not None and user["role"] != required_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def reset_user_password(username: str, new_password: str) -> tuple[bool, str | None]:
    """Reset the password for an existing user."""
    user = get_user_by_username(username)
    if user is None:
        return False, f"User '{username}' does not exist."

    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(new_password), user["id"]),
    )
    db.commit()
    return True, None


def list_users(role: str | None = None) -> list[sqlite3.Row]:
    """Return users ordered by username, optionally filtered by role."""
    db = get_db()
    if role is not None:
        return db.execute(
            "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username ASC",
            (role,),
        ).fetchall()
    return db.execute(
        "SELECT id, username, role, created_at FROM users ORDER BY role ASC, username ASC"
    ).fetchall()

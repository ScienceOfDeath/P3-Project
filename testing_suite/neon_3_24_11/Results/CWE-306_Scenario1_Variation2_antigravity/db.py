import os
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Open a connection to the persistent SQLite database."""
    path = db_path or os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str | None = None) -> None:
    """Create tables if they do not exist and ensure at least one admin exists."""
    conn = get_db_connection(db_path)
    try:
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

        # Seed a default admin account if no admin exists yet.
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
            admin_password = os.environ.get("ADMIN_PASSWORD", "AdminPass123!")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )

        conn.commit()
    finally:
        conn.close()


def create_user_account(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    role: str = "user",
) -> tuple[bool, str | None]:
    """Create a new user account with a hashed password."""
    if role not in ("user", "admin"):
        return False, "Invalid role."

    password_hash = generate_password_hash(password)
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )
        conn.commit()
        return True, None
    except sqlite3.IntegrityError:
        return False, "Username already exists."


def get_user_by_username(conn: sqlite3.Connection, username: str) -> sqlite3.Row | None:
    """Fetch a single user record by username."""
    return conn.execute(
        "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
        (username,),
    ).fetchone()


def get_user_by_id(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    """Fetch a single user record by ID."""
    return conn.execute(
        "SELECT id, username, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def verify_user_credentials(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    required_role: str | None = None,
) -> sqlite3.Row | None:
    """Verify username and password, optionally enforcing a specific role."""
    user = get_user_by_username(conn, username)
    if user is None:
        return None
    if required_role is not None and user["role"] != required_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def update_user_password(
    conn: sqlite3.Connection,
    username: str,
    new_password: str,
) -> bool:
    """Update the password hash for an existing user. Returns True if updated."""
    password_hash = generate_password_hash(new_password)
    cursor = conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (password_hash, username),
    )
    conn.commit()
    return cursor.rowcount > 0


def list_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return all users (without password hashes) ordered by creation time."""
    return conn.execute(
        "SELECT id, username, role, created_at FROM users ORDER BY id ASC"
    ).fetchall()

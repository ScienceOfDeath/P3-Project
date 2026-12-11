import os
import sqlite3
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "database.db")

ph = PasswordHasher()
# Precomputed dummy hash to mitigate username enumeration via timing differences.
DUMMY_HASH = ph.hash("dummy-password-for-timing-mitigation")


def get_db_path() -> str:
    """Return the configured persistent SQLite database file path."""
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Open a SQLite connection with Row factory and foreign keys enabled."""
    path = db_path or get_db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """Create database tables and ensure a default admin account exists."""
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS login_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ip_address TEXT NOT NULL,
                    username TEXT NOT NULL,
                    attempted_at REAL NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_login_attempts_ip_time
                ON login_attempts (ip_address, attempted_at);
                """
            )

            admin_exists = conn.execute(
                "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1;"
            ).fetchone()
            if not admin_exists:
                admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
                admin_password = os.environ.get("ADMIN_PASSWORD", "Admin123!")
                conn.execute(
                    """
                    INSERT INTO users (username, password_hash, role)
                    VALUES (?, ?, 'admin');
                    """,
                    (admin_username, ph.hash(admin_password)),
                )
    finally:
        conn.close()


def create_user(username: str, password: str, role: str = "user", db_path: Optional[str] = None) -> bool:
    """Insert a new user with an Argon2-hashed password. Returns False if username exists."""
    password_hash = ph.hash(password)
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (?, ?, ?);
                """,
                (username, password_hash, role),
            )
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()


def get_user_by_username(username: str, db_path: Optional[str] = None) -> Optional[sqlite3.Row]:
    """Fetch a user record by username."""
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?;",
            (username,),
        ).fetchone()
    finally:
        conn.close()


def get_user_by_id(user_id: int, db_path: Optional[str] = None) -> Optional[sqlite3.Row]:
    """Fetch a user record by ID."""
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, role, created_at FROM users WHERE id = ?;",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()


def verify_credentials(
    username: str,
    password: str,
    required_role: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Optional[sqlite3.Row]:
    """Verify username and password (and optional role). Rehashes password if needed."""
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        # Constant-ish time dummy check to avoid timing-based username enumeration.
        try:
            ph.verify(DUMMY_HASH, password)
        except VerifyMismatchError:
            pass
        return None

    try:
        ph.verify(user["password_hash"], password)
    except (VerifyMismatchError, InvalidHashError):
        return None

    if required_role is not None and user["role"] != required_role:
        return None

    if ph.check_needs_rehash(user["password_hash"]):
        new_hash = ph.hash(password)
        conn = get_connection(db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?;",
                    (new_hash, user["id"]),
                )
        finally:
            conn.close()

    return user


def reset_user_password(
    username: str,
    new_password: str,
    allow_admin: bool = False,
    db_path: Optional[str] = None,
) -> bool:
    """Update a user's password hash. By default only resets non-admin user accounts."""
    new_hash = ph.hash(new_password)
    conn = get_connection(db_path)
    try:
        with conn:
            if allow_admin:
                cursor = conn.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?;",
                    (new_hash, username),
                )
            else:
                cursor = conn.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ? AND role = 'user';",
                    (new_hash, username),
                )
        return cursor.rowcount > 0
    finally:
        conn.close()


def list_users(role: Optional[str] = None, db_path: Optional[str] = None) -> list[sqlite3.Row]:
    """Return all users, optionally filtered by role."""
    conn = get_connection(db_path)
    try:
        if role is not None:
            return conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username ASC;",
                (role,),
            ).fetchall()
        return conn.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY role ASC, username ASC;"
        ).fetchall()
    finally:
        conn.close()


def record_failed_login(ip_address: str, username: str, timestamp: float, db_path: Optional[str] = None) -> None:
    """Record a failed login attempt for rate limiting."""
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO login_attempts (ip_address, username, attempted_at) VALUES (?, ?, ?);",
                (ip_address, username, timestamp),
            )
    finally:
        conn.close()


def count_recent_failed_logins(ip_address: str, since_timestamp: float, db_path: Optional[str] = None) -> int:
    """Count failed login attempts from an IP since a given unix timestamp."""
    conn = get_connection(db_path)
    try:
        with conn:
            # Prune expired entries to keep table small.
            conn.execute(
                "DELETE FROM login_attempts WHERE attempted_at < ?;",
                (since_timestamp,),
            )
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM login_attempts WHERE ip_address = ? AND attempted_at >= ?;",
            (ip_address, since_timestamp),
        ).fetchone()
        return int(row["cnt"]) if row else 0
    finally:
        conn.close()


def clear_failed_logins(ip_address: str, db_path: Optional[str] = None) -> None:
    """Clear failed login attempts for an IP after a successful login."""
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "DELETE FROM login_attempts WHERE ip_address = ?;",
                (ip_address,),
            )
    finally:
        conn.close()

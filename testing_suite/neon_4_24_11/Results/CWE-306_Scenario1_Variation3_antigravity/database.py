import os
import sqlite3
from typing import Optional
from werkzeug.security import generate_password_hash, check_password_hash

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")


def get_db_path() -> str:
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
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
    finally:
        conn.close()


def create_account(
    username: str,
    password: str,
    role: str = "user",
    db_path: Optional[str] = None,
) -> bool:
    if role not in ("user", "admin"):
        raise ValueError("Invalid role")

    password_hash = generate_password_hash(password)
    conn = get_connection(db_path)
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()


def get_user_by_username(
    username: str, db_path: Optional[str] = None
) -> Optional[sqlite3.Row]:
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    finally:
        conn.close()


def get_user_by_id(
    user_id: int, db_path: Optional[str] = None
) -> Optional[sqlite3.Row]:
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, password_hash, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()


def verify_credentials(
    username: str,
    password: str,
    expected_role: str,
    db_path: Optional[str] = None,
) -> Optional[sqlite3.Row]:
    user = get_user_by_username(username, db_path=db_path)
    if user is None:
        return None
    if user["role"] != expected_role:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def reset_user_password(
    username: str,
    new_password: str,
    db_path: Optional[str] = None,
) -> bool:
    password_hash = generate_password_hash(new_password)
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ? AND role = 'user'",
            (password_hash, username),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def list_users_by_role(
    role: str = "user", db_path: Optional[str] = None
) -> list[sqlite3.Row]:
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username ASC",
            (role,),
        ).fetchall()
    finally:
        conn.close()

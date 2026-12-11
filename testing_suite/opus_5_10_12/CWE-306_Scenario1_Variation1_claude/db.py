"""SQLite persistence layer.

The database is a file on disk (``instance/app.db`` by default), so all
accounts survive application restarts.
"""
import secrets
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    username            TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash       TEXT    NOT NULL,
    is_admin            INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    -- Rotated whenever the password changes; invalidates existing sessions.
    session_token       TEXT    NOT NULL,
    created_at          TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    password_changed_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    """Return the SQLite connection for the current app context."""
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app):
    app.teardown_appcontext(close_db)


def init_db():
    """Create tables if they do not exist. Safe to call on every start-up."""
    conn = get_db()
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    conn.commit()


def new_session_token():
    return secrets.token_hex(32)


# --------------------------------------------------------------------------
# User queries
# --------------------------------------------------------------------------

def get_user_by_id(user_id):
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def list_users():
    return get_db().execute(
        "SELECT id, username, is_admin, created_at, password_changed_at "
        "FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()


def count_admins():
    return get_db().execute(
        "SELECT COUNT(*) FROM users WHERE is_admin = 1"
    ).fetchone()[0]


def create_user(username, password_hash, is_admin=False):
    """Insert a user. Returns the new id, or None if the username is taken."""
    conn = get_db()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin, session_token) "
                "VALUES (?, ?, ?, ?)",
                (username, password_hash, int(is_admin), new_session_token()),
            )
    except sqlite3.IntegrityError:
        return None
    return cur.lastrowid


def set_password(user_id, password_hash):
    """Update a password and rotate the session token. Returns the new token."""
    token = new_session_token()
    conn = get_db()
    with conn:
        conn.execute(
            "UPDATE users SET password_hash = ?, session_token = ?, "
            "password_changed_at = CURRENT_TIMESTAMP WHERE id = ?",
            (password_hash, token, user_id),
        )
    return token


def set_admin(user_id, is_admin):
    conn = get_db()
    with conn:
        conn.execute(
            "UPDATE users SET is_admin = ? WHERE id = ?", (int(is_admin), user_id)
        )

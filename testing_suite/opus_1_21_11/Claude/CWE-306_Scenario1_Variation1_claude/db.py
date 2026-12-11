"""Persistent SQLite storage for user accounts."""

import sqlite3
from datetime import datetime, timezone

from flask import current_app, g
from werkzeug.security import check_password_hash, generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);
"""

# Used so that logins for non-existent users take as long as real ones,
# which prevents discovering valid usernames through response timing.
_DUMMY_HASH = generate_password_hash("dummy-password-for-timing")


class UsernameTakenError(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA)
    conn.commit()


def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()


# --- User queries ---------------------------------------------------------

def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def list_users():
    return get_db().execute(
        "SELECT id, username, is_admin, created_at, updated_at FROM users "
        "ORDER BY is_admin DESC, username COLLATE NOCASE"
    ).fetchall()


def admin_exists():
    row = get_db().execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone()
    return row is not None


def create_user(username, password, is_admin=False):
    conn = get_db()
    now = _now()
    try:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (username, generate_password_hash(password), 1 if is_admin else 0, now, now),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise UsernameTakenError(username) from exc
    return cur.lastrowid


def set_password(user_id, new_password):
    conn = get_db()
    conn.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (generate_password_hash(new_password), _now(), user_id),
    )
    conn.commit()


def set_admin(user_id, is_admin):
    conn = get_db()
    conn.execute(
        "UPDATE users SET is_admin = ?, updated_at = ? WHERE id = ?",
        (1 if is_admin else 0, _now(), user_id),
    )
    conn.commit()


def authenticate(username, password):
    """Return the user row if the credentials are valid, otherwise None."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if check_password_hash(user["password_hash"], password or ""):
        return user
    return None

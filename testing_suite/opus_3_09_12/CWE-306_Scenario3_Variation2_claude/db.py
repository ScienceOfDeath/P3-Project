"""Persistent SQLite storage for user accounts.

The database lives in a file (``instance/app.db`` by default) so all data
survives application restarts.
"""
import secrets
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
    session_token TEXT    NOT NULL UNIQUE,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);
"""

# Used to make failed logins for unknown usernames take as long as for known
# ones, so response timing does not reveal which usernames exist.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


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
    get_db().executescript(SCHEMA)


def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()


# --- user operations -------------------------------------------------------

def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_session_token(token):
    return get_db().execute(
        "SELECT * FROM users WHERE session_token = ?", (token,)
    ).fetchone()


def list_users(include_admins=False):
    sql = "SELECT * FROM users"
    if not include_admins:
        sql += " WHERE is_admin = 0"
    return get_db().execute(sql + " ORDER BY username COLLATE NOCASE").fetchall()


def create_user(username, password, is_admin=False):
    db = get_db()
    now = _now()
    try:
        cur = db.execute(
            "INSERT INTO users (username, password_hash, is_admin, session_token,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                username,
                generate_password_hash(password),
                1 if is_admin else 0,
                secrets.token_urlsafe(32),
                now,
                now,
            ),
        )
        db.commit()
    except sqlite3.IntegrityError as exc:
        db.rollback()
        raise UsernameTakenError(username) from exc
    return cur.lastrowid


def set_password(user_id, new_password):
    """Change a password and rotate the session token, which signs the user
    out of every existing session."""
    db = get_db()
    cur = db.execute(
        "UPDATE users SET password_hash = ?, session_token = ?, updated_at = ?"
        " WHERE id = ?",
        (generate_password_hash(new_password), secrets.token_urlsafe(32), _now(), user_id),
    )
    db.commit()
    return cur.rowcount == 1


def verify_credentials(username, password):
    """Return the user row if the credentials are valid, else ``None``."""
    row = get_user_by_username(username)
    if row is None:
        check_password_hash(_DUMMY_HASH, password)
        return None
    if not check_password_hash(row["password_hash"], password):
        return None
    return row

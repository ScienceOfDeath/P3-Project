import sqlite3
import time
from contextlib import contextmanager

from flask import current_app, g


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    session_version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS account_tokens (
    digest TEXT PRIMARY KEY,
    purpose TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS account_tokens_user ON account_tokens(user_id);
CREATE INDEX IF NOT EXISTS account_tokens_expiry ON account_tokens(expires_at);

CREATE TABLE IF NOT EXISTS rate_limits (
    scope TEXT NOT NULL,
    subject TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL,
    PRIMARY KEY (scope, subject)
);
CREATE INDEX IF NOT EXISTS rate_limits_expiry ON rate_limits(expires_at);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def init_db(app):
    @app.teardown_appcontext
    def close_db(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        get_db().executescript(SCHEMA)


@contextmanager
def write_transaction():
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def allow_attempt(scope, subject, limit, window=900):
    now = int(time.time())
    with write_transaction() as db:
        db.execute("DELETE FROM rate_limits WHERE expires_at <= ?", (now,))
        row = db.execute(
            """
            INSERT INTO rate_limits (scope, subject, expires_at, attempts)
            VALUES (?, ?, ?, 1)
            ON CONFLICT (scope, subject) DO UPDATE SET attempts = attempts + 1
            RETURNING attempts
            """,
            (scope, subject, now + window),
        ).fetchone()
    return row["attempts"] <= limit

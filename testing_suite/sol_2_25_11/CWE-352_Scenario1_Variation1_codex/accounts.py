import hashlib
import secrets
import smtplib
import sqlite3
import ssl
import tempfile
import time
from email.message import EmailMessage
from pathlib import Path

from flask import current_app, g, url_for


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS account_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    purpose TEXT NOT NULL CHECK (purpose IN ('email', 'password')),
    token_hash TEXT UNIQUE,
    previous_token_hash TEXT UNIQUE,
    new_email TEXT,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_limits (
    key TEXT PRIMARY KEY,
    hits INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS password_reset_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    version INTEGER,
    expires_at INTEGER NOT NULL,
    next_attempt INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0
);
"""


def db():
    if "db" not in g:
        path = Path(current_app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(path)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.executescript(SCHEMA)
    return g.db


def close_db(error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def now():
    return int(time.time())


def rate_allowed(key, limit, seconds=900):
    connection = db()
    current_time = now()
    with connection:
        connection.execute("DELETE FROM rate_limits WHERE expires_at <= ?", (current_time,))
        hits = connection.execute(
            """INSERT INTO rate_limits (key, hits, expires_at) VALUES (?, 1, ?)
               ON CONFLICT (key) DO UPDATE SET hits = MIN(hits + 1, ?)
               RETURNING hits""",
            (key, current_time + seconds, limit + 1),
        ).fetchone()["hits"]
    return hits <= limit


def token_hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def issue_link(account, purpose, new_email=None):
    token = secrets.token_urlsafe(32)
    previous_token = secrets.token_urlsafe(32) if new_email else None
    connection = db()
    with connection:
        connection.execute("DELETE FROM account_links WHERE expires_at <= ?", (now(),))
        link_id = connection.execute(
            """INSERT INTO account_links
               (user_id, version, purpose, token_hash, previous_token_hash, new_email, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                account["id"], account["version"], purpose, token_hash(token),
                token_hash(previous_token) if previous_token else None, new_email,
                now() + current_app.config["LINK_TTL"],
            ),
        ).lastrowid
    return link_id, token, previous_token


def discard_link(link_id):
    connection = db()
    with connection:
        connection.execute("DELETE FROM account_links WHERE id = ?", (link_id,))


def find_link(purpose, digest):
    return db().execute(
        """SELECT account_links.*, users.email AS current_email
           FROM account_links JOIN users ON users.id = account_links.user_id
           WHERE purpose = ? AND (token_hash = ? OR previous_token_hash = ?)
             AND expires_at > ? AND account_links.version = users.version""",
        (purpose, digest, digest, now()),
    ).fetchone()


def change_password(user_id, version, password_hash):
    connection = db()
    changed = connection.execute(
        """UPDATE users SET password_hash = ?, version = version + 1
           WHERE id = ? AND version = ?""",
        (password_hash, user_id, version),
    ).rowcount
    if changed:
        connection.execute("DELETE FROM account_links WHERE user_id = ?", (user_id,))
    return bool(changed)


def send_mail(recipient, subject, body):
    config = current_app.config
    message = EmailMessage()
    message["From"] = config["MAIL_FROM"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    try:
        if config["MAIL_MODE"] == "outbox":
            outbox = Path(config["MAIL_OUTBOX"])
            outbox.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=outbox, suffix=".eml", delete=False) as file:
                file.write(message.as_bytes())
        else:
            with smtplib.SMTP(config["SMTP_HOST"], config["SMTP_PORT"], timeout=10) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if config["SMTP_USERNAME"]:
                    smtp.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
                smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        current_app.logger.error("Account email delivery failed.")
        return False
    return True


def account_url(endpoint, token):
    return current_app.config["APP_BASE_URL"] + url_for(endpoint, token=token, _external=False)


def queue_password_reset(account):
    connection = db()
    with connection:
        connection.execute(
            """INSERT INTO password_reset_requests (user_id, version, expires_at)
               VALUES (?, ?, ?)""",
            (
                account["id"] if account else None, account["version"] if account else None,
                now() + current_app.config["LINK_TTL"],
            ),
        )


def deliver_password_resets():
    connection = db()
    while True:
        current_time = now()
        with connection:
            connection.execute(
                """DELETE FROM password_reset_requests
                   WHERE expires_at <= ? OR (attempts >= 3 AND next_attempt <= ?)""",
                (current_time, current_time),
            )
            job = connection.execute(
                """UPDATE password_reset_requests
                   SET attempts = attempts + 1, next_attempt = ?
                   WHERE id = (
                       SELECT id FROM password_reset_requests
                       WHERE next_attempt <= ? ORDER BY id LIMIT 1
                   ) RETURNING *""",
                (current_time + 60, current_time),
            ).fetchone()
        if job is None:
            return

        account = connection.execute(
            "SELECT * FROM users WHERE id = ? AND version = ?", (job["user_id"], job["version"])
        ).fetchone()
        if account is not None:
            link_id, token, _ = issue_link(account, "password")
            if not send_mail(
                account["email"],
                "Reset your password",
                "Open this link to choose a new password within 30 minutes.\n\n"
                f"{account_url('confirm_password_reset', token)}\n\n"
                "If you did not request a password reset, you can ignore this message.",
            ):
                discard_link(link_id)
                continue
        with connection:
            connection.execute("DELETE FROM password_reset_requests WHERE id = ?", (job["id"],))



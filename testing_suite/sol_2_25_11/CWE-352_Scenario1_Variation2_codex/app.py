import hashlib
import os
import secrets
import smtplib
import sqlite3
import ssl
import time
from datetime import timedelta
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit

import click
from email_validator import EmailNotValidError, validate_email
from flask import (
    Blueprint, Flask, abort, current_app, flash, g, redirect, render_template,
    request, session, url_for,
)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


accounts = Blueprint("accounts", __name__)
PASSWORD_MIN = 15
PASSWORD_MAX = 128
LINK_LIFETIME = 30 * 60
RATE_WINDOW = 15 * 60
DUMMY_HASH = generate_password_hash(secrets.token_urlsafe())
RESET_RESPONSE = "If an account matches that address, we’ll send a password reset link."
INVALID_LINK = "This link is invalid or has expired. Request a new link to try again."


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.path.join(app.instance_path, "accounts.sqlite3"),
        PUBLIC_ORIGIN="http://127.0.0.1:5000",
        SMTP_HOST=None,
        SMTP_PORT=587,
        SMTP_SECURITY="starttls",
        SMTP_USERNAME=None,
        SMTP_PASSWORD=None,
        MAIL_FROM=None,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    app.config.from_prefixed_env(prefix="ACCOUNT")
    if config:
        app.config.update(config)
    secret = app.config["SECRET_KEY"]
    if not isinstance(secret, str) or len(secret) < 32:
        raise RuntimeError("Set ACCOUNT_SECRET_KEY to a persistent random secret of at least 32 characters.")

    origin = urlsplit(app.config["PUBLIC_ORIGIN"])
    local = origin.hostname in {"127.0.0.1", "localhost", "::1"}
    if (
        not origin.hostname or origin.username is not None or origin.path not in {"", "/"}
        or origin.query or origin.fragment
        or (origin.scheme != "https" and not (local and origin.scheme == "http"))
    ):
        raise RuntimeError("Set ACCOUNT_PUBLIC_ORIGIN to an HTTPS origin or a loopback HTTP origin.")
    app.config["PUBLIC_ORIGIN"] = app.config["PUBLIC_ORIGIN"].rstrip("/")
    app.config["SESSION_COOKIE_SECURE"] = origin.scheme == "https"
    app.config["TRUSTED_HOSTS"] = [origin.hostname]
    if local:
        app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1", "[::1]"]
    smtp_security = app.config["SMTP_SECURITY"]
    if smtp_security not in {"ssl", "starttls", "plain"}:
        raise RuntimeError("Set ACCOUNT_SMTP_SECURITY to ssl, starttls, or plain.")
    if smtp_security == "plain" and app.config["SMTP_HOST"] not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Plain SMTP is available only for a loopback SMTP server.")

    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db)
    app.cli.add_command(create_user)
    app.cli.add_command(deliver_reset_mail)
    app.register_blueprint(accounts)
    return app


def db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


@click.command("init-db")
@with_appcontext
def init_db():
    Path(current_app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    db().executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL,
            email_key TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            auth_version INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS account_links (
            digest TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            purpose TEXT NOT NULL CHECK (purpose IN ('email', 'password')),
            auth_version INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            new_email TEXT,
            new_email_key TEXT
        );
        CREATE INDEX IF NOT EXISTS account_links_user ON account_links(user_id);
        CREATE INDEX IF NOT EXISTS account_links_expiry ON account_links(expires_at);
        CREATE TABLE IF NOT EXISTS rate_limits (
            scope TEXT NOT NULL,
            bucket INTEGER NOT NULL,
            hits INTEGER NOT NULL,
            PRIMARY KEY (scope, bucket)
        );
        CREATE INDEX IF NOT EXISTS rate_limits_bucket ON rate_limits(bucket);
        CREATE TABLE IF NOT EXISTS reset_mail (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            auth_version INTEGER,
            expires_at INTEGER NOT NULL,
            next_attempt_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS reset_mail_due ON reset_mail(next_attempt_at);
    """)
    click.echo("Account database initialized.")


@click.command("create-user")
@click.argument("email")
@click.password_option(confirmation_prompt=True)
@with_appcontext
def create_user(email, password):
    """Create an account for an address whose ownership has been verified."""
    try:
        address, key = normalize_email(email)
    except EmailNotValidError as error:
        raise click.ClickException(str(error)) from error
    if not valid_new_password(password):
        raise click.ClickException(password_length_message())

    password_hash = generate_password_hash(password)
    try:
        with db() as connection:
            connection.execute(
                "INSERT INTO users (email, email_key, password_hash) VALUES (?, ?, ?)",
                (address, key, password_hash),
            )
    except sqlite3.IntegrityError as error:
        raise click.ClickException("An account already uses that email address.") from error
    click.echo("Account created.")


def normalize_email(value):
    address = validate_email(
        value.strip(), check_deliverability=False, allow_smtputf8=False,
    ).ascii_email
    return address, address.lower()


def valid_new_password(password):
    return PASSWORD_MIN <= len(password) <= PASSWORD_MAX


def password_length_message():
    return f"Use between {PASSWORD_MIN} and {PASSWORD_MAX} characters for your password."


def new_password_error(password, confirmation):
    if not valid_new_password(password):
        return password_length_message()
    if password != confirmation:
        return "The new passwords do not match."
    return None


def password_matches(password, password_hash):
    return 0 < len(password) <= PASSWORD_MAX and check_password_hash(password_hash, password)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def within_rate_limit(scope, identity, limit):
    bucket = int(time.time()) // RATE_WINDOW
    key = f"{scope}:{digest(identity)}"
    with db() as connection:
        connection.execute("DELETE FROM rate_limits WHERE bucket < ?", (bucket,))
        hits = connection.execute(
            """
            INSERT INTO rate_limits (scope, bucket, hits) VALUES (?, ?, 1)
            ON CONFLICT (scope, bucket) DO UPDATE SET hits = MIN(hits + 1, ?)
            RETURNING hits
            """,
            (key, bucket, limit + 1),
        ).fetchone()["hits"]
    return hits <= limit


def limit_ip(scope, limit):
    if not within_rate_limit(scope, request.remote_addr or "unknown", limit):
        abort(429)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@accounts.app_context_processor
def template_values():
    return {
        "csrf_token": csrf_token,
        "password_min": PASSWORD_MIN,
        "password_max": PASSWORD_MAX,
    }


@accounts.before_request
def load_account():
    g.user = None
    if "user" in session:
        g.user = db().execute(
            "SELECT * FROM users WHERE id = ? AND auth_version = ?",
            (session["user"], session.get("auth_version")),
        ).fetchone()
        if g.user is None:
            session.clear()
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, "The form expired. Reload the page and try again.")


@accounts.after_request
def account_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'self'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    )
    return response


def send_mail(recipient, subject, body):
    config = current_app.config
    if not config["SMTP_HOST"] or not config["MAIL_FROM"]:
        current_app.logger.error("Account email requires SMTP_HOST and MAIL_FROM.")
        return False
    message = EmailMessage()
    message["From"] = config["MAIL_FROM"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    options = {"host": config["SMTP_HOST"], "port": config["SMTP_PORT"], "timeout": 10}
    try:
        if config["SMTP_SECURITY"] == "ssl":
            client = smtplib.SMTP_SSL(**options, context=context)
        else:
            client = smtplib.SMTP(**options)
        with client:
            if config["SMTP_SECURITY"] == "starttls":
                client.starttls(context=context)
            if config["SMTP_USERNAME"]:
                client.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
            client.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        current_app.logger.warning("Account email delivery failed (%s).", type(error).__name__)
        return False
    return True


def issue_link(user, purpose, new_email=None, new_email_key=None):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with db() as connection:
        connection.execute("DELETE FROM account_links WHERE expires_at <= ?", (now,))
        inserted = connection.execute(
            """
            INSERT INTO account_links
                (digest, user_id, purpose, auth_version, expires_at, new_email, new_email_key)
            SELECT ?, id, ?, auth_version, ?, ?, ? FROM users
            WHERE id = ? AND auth_version = ?
            """,
            (digest(token), purpose, now + LINK_LIFETIME, new_email, new_email_key,
             user["id"], user["auth_version"]),
        )
    return token if inserted.rowcount else None


def mailed_link(endpoint, token):
    path = current_app.url_map.bind("").build(endpoint, {"token": token})
    return current_app.config["PUBLIC_ORIGIN"] + path


def queue_password_reset(key):
    now = int(time.time())
    with db() as connection:
        connection.execute(
            """
            INSERT INTO reset_mail (user_id, auth_version, expires_at, next_attempt_at)
            SELECT users.id, users.auth_version, ?, ?
            FROM (SELECT ? AS email_key) AS requested
            LEFT JOIN users ON users.email_key = requested.email_key
            """,
            (now + LINK_LIFETIME, now, key),
        )


@click.command("deliver-reset-mail")
@click.option("--watch", is_flag=True, help="Keep checking for new reset requests.")
@with_appcontext
def deliver_reset_mail(watch):
    """Deliver queued password reset emails."""
    while True:
        if not process_reset_mail():
            if not watch:
                return
            time.sleep(1)


def process_reset_mail():
    now = int(time.time())
    with db() as connection:
        connection.execute("DELETE FROM reset_mail WHERE expires_at <= ?", (now,))
        # Move a claimed job out of the ready set until delivery succeeds or the lease expires.
        job = connection.execute(
            """
            UPDATE reset_mail SET next_attempt_at = ?
            WHERE id = (
                SELECT id FROM reset_mail WHERE next_attempt_at <= ? ORDER BY next_attempt_at, id LIMIT 1
            )
            RETURNING *
            """,
            (now + 120, now),
        ).fetchone()
    if job is None:
        return False

    user = db().execute(
        "SELECT * FROM users WHERE id = ? AND auth_version = ?",
        (job["user_id"], job["auth_version"]),
    ).fetchone()
    token = issue_link(user, "password") if user else None
    if token and not send_mail(
        user["email"], "Reset your password",
        f"Choose a new password within 30 minutes:\n\n"
        f"{mailed_link('accounts.recover_password', token)}\n\n"
        "If you did not request a password reset, you can ignore this email.",
    ):
        return True
    with db() as connection:
        connection.execute(
            "DELETE FROM reset_mail WHERE id = ? AND next_attempt_at = ?",
            (job["id"], job["next_attempt_at"]),
        )
    return True


def read_link(purpose):
    token = request.form.get("token", "") if request.method == "POST" else request.args.get("token", "")
    if len(token) != 43 or not token.isascii():
        return token, None
    link = db().execute(
        """
        SELECT account_links.*, users.email AS current_email
        FROM account_links JOIN users ON users.id = account_links.user_id
        WHERE digest = ? AND purpose = ? AND expires_at > ?
          AND account_links.auth_version = users.auth_version
        """,
        (digest(token), purpose, int(time.time())),
    ).fetchone()
    return token, link


def update_credentials(user_id, version, *, password_hash=None, email=None, link=None):
    with db() as connection:
        if link is not None:
            consumed = connection.execute(
                "DELETE FROM account_links WHERE digest = ? AND expires_at > ?",
                (link["digest"], int(time.time())),
            )
            if not consumed.rowcount:
                return False
        if email is None:
            updated = connection.execute(
                """
                UPDATE users SET password_hash = ?, auth_version = auth_version + 1
                WHERE id = ? AND auth_version = ?
                """,
                (password_hash, user_id, version),
            )
        else:
            updated = connection.execute(
                """
                UPDATE users SET email = ?, email_key = ?, auth_version = auth_version + 1
                WHERE id = ? AND auth_version = ?
                """,
                (*email, user_id, version),
            )
        if updated.rowcount:
            connection.execute("DELETE FROM account_links WHERE user_id = ?", (user_id,))
    return bool(updated.rowcount)


@accounts.get("/")
def index():
    return render_template("index.html")


@accounts.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for(".user"))
    if request.method == "POST":
        limit_ip("login-ip", 30)
        try:
            _, key = normalize_email(request.form.get("email", ""))
        except EmailNotValidError:
            key = ""
        allowed = within_rate_limit("login-email", key, 15)
        user = db().execute("SELECT * FROM users WHERE email_key = ?", (key,)).fetchone()
        password = request.form.get("password", "")
        if allowed and password_matches(password, user["password_hash"] if user else DUMMY_HASH) and user:
            session.clear()
            session["user"] = user["id"]
            session["auth_version"] = user["auth_version"]
            return redirect(url_for(".user"), code=303)
        flash("The email or password is incorrect, or there have been too many attempts.", "error")
    return render_template("login.html")


@accounts.post("/logout")
def logout():
    session.clear()
    return redirect(url_for(".index"), code=303)


@accounts.get("/user")
def user():
    if g.user is None:
        return redirect(url_for(".login"))
    return render_template("user.html")


def reauthenticate(scope):
    if g.user is None:
        abort(401)
    limit_ip(scope, 30)
    if not within_rate_limit(scope, str(g.user["id"]), 10):
        abort(429)
    if not password_matches(request.form.get("current_password", ""), g.user["password_hash"]):
        flash("The current password is incorrect.", "error")
        return False
    return True


@accounts.post("/user/update-email")
def update_email():
    if reauthenticate("email-change"):
        try:
            address, key = normalize_email(request.form.get("email", ""))
        except EmailNotValidError:
            flash("Enter a valid email address.", "error")
        else:
            if db().execute("SELECT 1 FROM users WHERE email_key = ?", (key,)).fetchone():
                flash("Choose a different email address.", "error")
            else:
                token = issue_link(g.user, "email", address, key)
                if token and send_mail(
                    address, "Confirm your new email address",
                    f"Confirm your new sign-in email within 30 minutes:\n\n"
                    f"{mailed_link('accounts.confirm_email', token)}\n\n"
                    "If you did not request this change, you can ignore this email.",
                ):
                    send_mail(
                        g.user["email"], "Email change requested",
                        "Someone requested a change to your account email. If this wasn’t you, "
                        "sign in and change your password to cancel pending account links.",
                    )
                    flash("Check your new email inbox for a confirmation link.")
                else:
                    flash("We couldn’t send the confirmation email. Try again.", "error")
    return redirect(url_for(".user"), code=303)


@accounts.route("/user/confirm-email", methods=["GET", "POST"])
def confirm_email():
    if request.method == "POST":
        limit_ip("confirm-email-ip", 30)
    token, link = read_link("email")
    if link is None:
        return render_template("invalid_link.html", message=INVALID_LINK, email_change=True), 400
    if request.method == "GET":
        return render_template("confirm_email.html", token=token, email=link["new_email"])
    try:
        updated = update_credentials(
            link["user_id"], link["auth_version"],
            email=(link["new_email"], link["new_email_key"]), link=link,
        )
    except sqlite3.IntegrityError:
        return render_template(
            "invalid_link.html", message="This email address is no longer available.",
            email_change=True,
        ), 409
    if not updated:
        return render_template("invalid_link.html", message=INVALID_LINK, email_change=True), 400
    send_mail(
        link["current_email"], "Your account email changed",
        "Your account email was changed. If this wasn’t you, contact the site administrator.",
    )
    if session.get("user") == link["user_id"]:
        session.clear()
    flash("Email updated. You can now sign in with your new address.")
    return redirect(url_for(".login"), code=303)


@accounts.post("/user/reset-password")
def reset_password():
    if not reauthenticate("password-change"):
        return redirect(url_for(".user"), code=303)
    password = request.form.get("password", "")
    error = new_password_error(password, request.form.get("password_confirmation", ""))
    if error:
        flash(error, "error")
        return redirect(url_for(".user"), code=303)
    if not update_credentials(
        g.user["id"], g.user["auth_version"], password_hash=generate_password_hash(password),
    ):
        abort(409, "The account changed. Sign in again.")
    return password_updated(g.user["id"], g.user["email"])


@accounts.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        limit_ip("forgot-password-ip", 12)
        try:
            _, key = normalize_email(request.form.get("email", ""))
        except EmailNotValidError:
            key = ""
        if key and within_rate_limit("forgot-password-email", key, 3):
            queue_password_reset(key)
        flash(RESET_RESPONSE)
        return redirect(url_for(".forgot_password"), code=303)
    return render_template("forgot_password.html")


@accounts.route("/reset-password", methods=["GET", "POST"])
def recover_password():
    if request.method == "POST":
        limit_ip("recover-password-ip", 30)
    token, link = read_link("password")
    if link is None:
        return render_template("invalid_link.html", message=INVALID_LINK), 400
    if request.method == "GET":
        return render_template("reset_password.html", token=token)

    password = request.form.get("password", "")
    error = new_password_error(password, request.form.get("password_confirmation", ""))
    if error:
        flash(error, "error")
        return render_template("reset_password.html", token=token), 400
    if not update_credentials(
        link["user_id"], link["auth_version"], password_hash=generate_password_hash(password),
        link=link,
    ):
        return render_template("invalid_link.html", message=INVALID_LINK), 400
    return password_updated(link["user_id"], link["current_email"])


def password_updated(user_id, email):
    send_mail(
        email, "Your account password changed",
        "Your account password was changed. If this wasn’t you, reset your password immediately.",
    )
    if session.get("user") == user_id:
        session.clear()
    flash("Password updated. Sign in with your new password.")
    return redirect(url_for(".login"), code=303)


if __name__ == "__main__":
    create_app().run()

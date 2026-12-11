import hashlib
import hmac
import os
import secrets
import smtplib
import ssl
import sqlite3
import time
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit

import click
from email_validator import EmailNotValidError, validate_email
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request,
    session, url_for,
)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


TOKEN_LIFETIME = 30 * 60
RESET_RESPONSE = "If an account matches that email, a password reset link will be sent."
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE") or str(Path(app.instance_path) / "accounts.sqlite3"),
        APP_BASE_URL=os.environ.get("APP_BASE_URL", "http://localhost:5000"),
        SMTP_HOST=os.environ.get("SMTP_HOST", ""),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_TLS=os.environ.get("SMTP_TLS", "starttls"),
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME", ""),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD", ""),
        MAIL_FROM=os.environ.get("MAIL_FROM", ""),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    base_url = urlsplit(app.config["APP_BASE_URL"])
    if (
        base_url.scheme not in {"https", "http"} or not base_url.hostname
        or base_url.username is not None or base_url.path not in {"", "/"}
        or base_url.query or base_url.fragment
    ):
        raise ValueError("APP_BASE_URL must be an HTTP(S) origin.")
    if app.config["SMTP_TLS"] not in {"starttls", "ssl", "none"}:
        raise ValueError("SMTP_TLS must be starttls, ssl, or none.")
    if app.config["SMTP_TLS"] == "none" and app.config["SMTP_USERNAME"]:
        raise ValueError("SMTP authentication requires TLS.")
    app.config["SESSION_COOKIE_SECURE"] = base_url.scheme == "https"

    app.teardown_appcontext(close_db)
    app.before_request(load_account_and_check_csrf)
    app.after_request(protect_account_responses)
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.cli.add_command(create_user)

    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/login", view_func=login, methods=["GET", "POST"])
    app.add_url_rule("/logout", view_func=logout, methods=["POST"])
    app.add_url_rule("/user", view_func=user)
    app.add_url_rule("/user/update-email", view_func=update_mail, methods=["POST"])
    app.add_url_rule("/user/confirm-email", view_func=confirm_mail, methods=["GET", "POST"])
    app.add_url_rule("/user/reset-password", view_func=reset_password, methods=["POST"])
    app.add_url_rule("/forgot-password", view_func=forgot_password, methods=["GET", "POST"])
    app.add_url_rule("/reset-password", view_func=recover_password, methods=["GET", "POST"])
    return app


def get_db():
    if "db" not in g:
        path = Path(current_app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        db = g.db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(
            """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY,
                    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    password_hash TEXT NOT NULL,
                    auth_version INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS account_links (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    purpose TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    new_email TEXT,
                    issued_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    PRIMARY KEY (user_id, purpose)
                );
                CREATE TABLE IF NOT EXISTS rate_limits (
                    scope TEXT NOT NULL,
                    identity TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    PRIMARY KEY (scope, identity)
                );
                CREATE INDEX IF NOT EXISTS rate_limits_expiry ON rate_limits(expires_at);
            """
        )
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def normalize_email(value):
    try:
        # ASCII addresses can be delivered by SMTP servers without SMTPUTF8.
        return validate_email(
            value.strip(), check_deliverability=False, allow_smtputf8=False
        ).ascii_email
    except EmailNotValidError:
        return None


def password_error(password, confirmation):
    if not 12 <= len(password) <= 128:
        return "Use a password between 12 and 128 characters."
    if password != confirmation:
        return "The new passwords do not match."
    return None


@click.command("create-user")
@click.argument("email")
@click.password_option()
@with_appcontext
def create_user(email, password):
    """Create an account for an email address you control or have verified."""
    email = normalize_email(email)
    if not email:
        raise click.ClickException("Enter a valid email address.")
    error = password_error(password, password)
    if error:
        raise click.ClickException(error)
    db = get_db()
    try:
        with db:
            db.execute(
                "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                (email, generate_password_hash(password)),
            )
    except sqlite3.IntegrityError as exc:
        raise click.ClickException("An account already uses that email.") from exc
    click.echo(f"Created account for {email}.")


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def load_account_and_check_csrf():
    if request.method == "POST":
        submitted = request.form.get("csrf_token", "").encode()
        expected = session.get("csrf_token", "").encode()
        if not expected or not hmac.compare_digest(expected, submitted):
            abort(400, "The form has expired. Reload the page and try again.")
    g.account = None
    if "user_id" in session:
        g.account = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND auth_version = ?",
            (session["user_id"], session["auth_version"]),
        ).fetchone()
        if g.account is None:
            session.clear()
            if request.method == "POST":
                return redirect(url_for("login"), code=303)


def protect_account_responses(response):
    if request.endpoint not in {None, "static"}:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
    return response


def rate_limited(scope, identity, limit, seconds):
    now = int(time.time())
    db = get_db()
    with db:
        db.execute("DELETE FROM rate_limits WHERE expires_at <= ?", (now,))
        attempts = db.execute(
            """
            INSERT INTO rate_limits (scope, identity, attempts, expires_at) VALUES (?, ?, 1, ?)
            ON CONFLICT (scope, identity) DO UPDATE SET attempts = MIN(attempts + 1, ?)
            RETURNING attempts
            """,
            (scope, str(identity), now + seconds, limit + 1),
        ).fetchone()["attempts"]
    return attempts > limit


def sign_in(account, version=None):
    session.clear()
    session["user_id"] = account["id"]
    session["auth_version"] = account["auth_version"] if version is None else version


def current_password_valid():
    password = request.form.get("current_password", "")
    return len(password) <= 128 and check_password_hash(g.account["password_hash"], password)


def send_account_email(recipient, subject, body):
    config = current_app.config
    if not config["SMTP_HOST"] or not config["MAIL_FROM"]:
        raise OSError("SMTP_HOST and MAIL_FROM must be configured.")
    message = EmailMessage()
    message["From"] = config["MAIL_FROM"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    tls = config["SMTP_TLS"]
    address = (config["SMTP_HOST"], config["SMTP_PORT"])
    context = ssl.create_default_context()
    if tls == "ssl":
        connection = smtplib.SMTP_SSL(*address, timeout=5, context=context)
    else:
        connection = smtplib.SMTP(*address, timeout=5)
    with connection as smtp:
        if tls == "starttls":
            smtp.starttls(context=context)
        if config["SMTP_USERNAME"]:
            smtp.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
        smtp.send_message(message)


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue_account_link(account, purpose, endpoint, recipient, subject, new_email=None):
    token = secrets.token_urlsafe(32)
    digest = token_digest(token)
    now = int(time.time())
    db = get_db()
    with db:
        issued = db.execute(
            """
            INSERT INTO account_links (user_id, purpose, token_hash, new_email, issued_at, expires_at)
            SELECT id, ?, ?, ?, ?, ? FROM users WHERE id = ? AND auth_version = ?
            ON CONFLICT (user_id, purpose) DO UPDATE SET
                token_hash = excluded.token_hash, new_email = excluded.new_email,
                issued_at = excluded.issued_at, expires_at = excluded.expires_at
            WHERE account_links.issued_at <= ? OR account_links.new_email != excluded.new_email
            """,
            (purpose, digest, new_email, now, now + TOKEN_LIFETIME,
             account["id"], account["auth_version"], now - 60),
        ).rowcount
    if not issued:
        return "skipped"
    origin = current_app.config["APP_BASE_URL"].rstrip("/")
    link = origin + url_for(endpoint, token=token)
    try:
        send_account_email(
            recipient, subject,
            f"{subject}\n\n{link}\n\n"
            "This link expires in 30 minutes. If you did not request it, you can ignore this message.",
        )
    except (OSError, ValueError):
        current_app.logger.error("Could not send account email for %s.", purpose)
        with db:
            db.execute("DELETE FROM account_links WHERE token_hash = ?", (digest,))
        return "failed"
    return "sent"


def lookup_link(db, token, purpose):
    if len(token) != 43:
        return None
    return db.execute(
        """
        SELECT users.*, account_links.new_email FROM account_links
        JOIN users ON users.id = account_links.user_id
        WHERE token_hash = ? AND purpose = ? AND expires_at > ?
        """,
        (token_digest(token), purpose, int(time.time())),
    ).fetchone()


def change_credentials(db, account, *, email=None, password_hash=None):
    changed = db.execute(
        """
        UPDATE users
        SET email = COALESCE(?, email), password_hash = COALESCE(?, password_hash),
            auth_version = auth_version + 1
        WHERE id = ? AND auth_version = ?
        """,
        (email, password_hash, account["id"], account["auth_version"]),
    ).rowcount
    if changed:
        db.execute("DELETE FROM account_links WHERE user_id = ?", (account["id"],))
    return bool(changed)


def index():
    return render_template("index.html")


def login():
    if request.method == "GET":
        return render_template("login.html")
    if rate_limited("login", request.remote_addr, 10, 600):
        return render_template("login.html", error="Too many attempts. Try again later."), 429
    email = normalize_email(request.form.get("email", ""))
    password = request.form.get("password", "")
    account = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
    if len(password) <= 128 and check_password_hash(password_hash, password) and account:
        sign_in(account)
        return redirect(url_for("user"), code=303)
    return render_template("login.html", error="Invalid email or password."), 401


def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


def user():
    if g.account is None:
        return redirect(url_for("login"))
    return render_template("user.html")


def authorize_change():
    if g.account is None:
        return redirect(url_for("login"), code=303)
    if rate_limited("account-change", g.account["id"], 10, 600):
        flash("Too many attempts. Try again later.", "error")
    elif not current_password_valid():
        flash("The current password is incorrect.", "error")
    else:
        return None
    return redirect(url_for("user"), code=303)


def update_mail():
    denied = authorize_change()
    if denied is not None:
        return denied
    new_email = normalize_email(request.form.get("email", ""))
    if not new_email:
        flash("Enter a valid email address.", "error")
    elif get_db().execute("SELECT 1 FROM users WHERE email = ?", (new_email,)).fetchone():
        flash("Choose an email address that is not already in use.", "error")
    else:
        status = issue_account_link(
            g.account, "email", "confirm_mail", new_email, "Confirm your new email address",
            new_email=new_email,
        )
        if status == "failed":
            flash("We couldn't send the confirmation email. Try again later.", "error")
        else:
            flash("Check your new email address for a confirmation link.", "success")
    return redirect(url_for("user"), code=303)


def reset_password():
    denied = authorize_change()
    if denied is not None:
        return denied
    password = request.form.get("password", "")
    error = password_error(password, request.form.get("confirmation", ""))
    if error:
        flash(error, "error")
        return redirect(url_for("user"), code=303)

    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        changed = change_credentials(db, g.account, password_hash=password_hash)
    if not changed:
        session.clear()
        flash("Sign in again to change your password.", "error")
        return redirect(url_for("login"), code=303)
    sign_in(g.account, g.account["auth_version"] + 1)
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"), code=303)


def forgot_password():
    if request.method == "GET":
        return render_template("forgot_password.html")
    if not rate_limited("password-recovery", request.remote_addr, 5, 900):
        email = normalize_email(request.form.get("email", ""))
        account = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if account:
            issue_account_link(account, "password", "recover_password", account["email"],
                               "Reset your password")
    flash(RESET_RESPONSE, "success")
    return redirect(url_for("forgot_password"), code=303)


def finish_account_link(purpose):
    endpoint = "confirm_mail" if purpose == "email" else "recover_password"
    template = "account_link.html"
    token = (request.args if request.method == "GET" else request.form).get("token", "")
    db = get_db()
    account = lookup_link(db, token, purpose)
    if account is None:
        return render_template(template, purpose=purpose, invalid=True), 400
    if request.method == "GET":
        return render_template(template, purpose=purpose, token=token, email=account["new_email"])

    password_hash = None
    if purpose == "password":
        password = request.form.get("password", "")
        error = password_error(password, request.form.get("confirmation", ""))
        if error:
            return render_template(template, purpose=purpose, token=token, error=error), 400
        password_hash = generate_password_hash(password)

    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            account = lookup_link(db, token, purpose)
            if account is None:
                return render_template(template, purpose=purpose, invalid=True), 400
            change_credentials(db, account, email=account["new_email"], password_hash=password_hash)
    except sqlite3.IntegrityError:
        flash("That email address is already in use. Request a link for a different address.", "error")
        return redirect(url_for(endpoint, token=token), code=303)

    if purpose == "email":
        flash_message = "Your email address has been changed."
        if g.account and g.account["id"] == account["id"] and (
            g.account["auth_version"] == account["auth_version"]
        ):
            sign_in(account, account["auth_version"] + 1)
            flash(flash_message, "success")
            return redirect(url_for("user"), code=303)
    else:
        flash_message = "Your password has been reset. Sign in with your new password."
    if session.get("user_id") == account["id"]:
        session.clear()
    flash(flash_message, "success")
    return redirect(url_for("login"), code=303)


def confirm_mail():
    return finish_account_link("email")


def recover_password():
    return finish_account_link("password")


app = create_app()

if __name__ == "__main__":
    app.run()

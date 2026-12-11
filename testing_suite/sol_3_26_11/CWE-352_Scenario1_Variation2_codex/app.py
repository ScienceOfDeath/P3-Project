import hashlib
import os
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash


LINK_LIFETIME = 30 * 60
RATE_WINDOW = 15 * 60
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe())
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    auth_version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS pending_email_changes (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    current_token TEXT UNIQUE,
    new_token TEXT UNIQUE,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS password_resets (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS password_resets_user ON password_resets(user_id);
CREATE TABLE IF NOT EXISTS rate_limits (
    scope TEXT NOT NULL,
    subject TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL,
    PRIMARY KEY (scope, subject)
);
CREATE INDEX IF NOT EXISTS rate_limits_expiry ON rate_limits(expires_at);
"""


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY"),
        DATABASE=os.getenv("DATABASE") or str(Path(app.instance_path) / "accounts.sqlite3"),
        APP_ORIGIN=os.getenv("APP_ORIGIN", "http://127.0.0.1:5000"),
        SMTP_HOST=os.getenv("SMTP_HOST"),
        SMTP_PORT=int(os.getenv("SMTP_PORT", "587")),
        SMTP_MODE=os.getenv("SMTP_MODE", "starttls"),
        SMTP_USER=os.getenv("SMTP_USER"),
        SMTP_PASSWORD=os.getenv("SMTP_PASSWORD"),
        MAIL_FROM=os.getenv("MAIL_FROM"),
        TRUSTED_PROXY_HOPS=int(os.getenv("TRUSTED_PROXY_HOPS", "0")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=8 * 60 * 60,
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if config:
        app.config.update(config)
    if not app.secret_key or len(app.secret_key) < 32:
        raise RuntimeError("Set SECRET_KEY to a random value of at least 32 characters.")

    origin = urlsplit(app.config["APP_ORIGIN"])
    if (
        not origin.hostname or origin.username is not None or origin.query or origin.fragment
        or origin.path not in ("", "/")
        or not (origin.scheme == "https" or origin.scheme == "http" and origin.hostname in LOOPBACK)
    ):
        raise RuntimeError("Set APP_ORIGIN to the site's HTTPS origin or a local HTTP origin.")
    app.config["APP_ORIGIN"] = origin.geturl().rstrip("/")
    app.config["SESSION_COOKIE_SECURE"] = origin.scheme == "https"
    app.config["TRUSTED_HOSTS"] = [origin.hostname]
    if origin.hostname in LOOPBACK:
        app.config["TRUSTED_HOSTS"] = list(LOOPBACK)
    mode = app.config["SMTP_MODE"]
    if mode not in {"starttls", "ssl", "plain"}:
        raise RuntimeError("SMTP_MODE must be starttls, ssl, or plain.")
    if mode == "plain" and app.config["SMTP_HOST"] not in LOOPBACK:
        raise RuntimeError("Plain SMTP requires a loopback host.")
    if bool(app.config["SMTP_USER"]) != bool(app.config["SMTP_PASSWORD"]):
        raise RuntimeError("Set both SMTP_USER and SMTP_PASSWORD to enable SMTP login.")
    proxy_hops = app.config["TRUSTED_PROXY_HOPS"]
    if proxy_hops < 0:
        raise RuntimeError("TRUSTED_PROXY_HOPS must be zero or greater.")
    if proxy_hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxy_hops, x_proto=0)

    app.teardown_appcontext(close_db)
    Path(app.config["DATABASE"]).resolve().parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
    app.extensions["recovery_executor"] = ThreadPoolExecutor(max_workers=4)
    app.extensions["recovery_slots"] = threading.BoundedSemaphore(16)
    app.before_request(load_user_and_check_csrf)
    app.after_request(protect_account_pages)
    app.context_processor(lambda: {"csrf_token": csrf_token})
    app.cli.add_command(create_user)
    app.register_blueprint(accounts)
    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe()
    return session["csrf_token"]


def load_user_and_check_csrf():
    g.user = None
    if "user" in session:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND auth_version = ?",
            (session["user"], session.get("auth_version")),
        ).fetchone()
        if g.user is None:
            session.clear()
    if request.method == "POST":
        if request.endpoint in {"accounts.update_email", "accounts.reset_password", "accounts.logout"}:
            if g.user is None:
                abort(401)
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            abort(400, "The form expired. Reload the page and try again.")


def protect_account_pages(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def normalize_email(value):
    email = validate_email(
        value.strip(), check_deliverability=False, allow_smtputf8=False,
    )
    return email.ascii_email.lower()


def submitted_email(field="email"):
    try:
        return normalize_email(request.form.get(field, ""))
    except EmailNotValidError:
        return None


def password_error(password, confirmation):
    if not 15 <= len(password) <= 128:
        return "Use 15 to 128 characters for the new password."
    if password != confirmation:
        return "The new passwords do not match."
    return None


@click.command("create-user")
@click.argument("email")
@click.password_option()
@with_appcontext
def create_user(email, password):
    """Create an account for a user whose email address you have verified."""
    try:
        email = normalize_email(email)
    except EmailNotValidError as error:
        raise click.ClickException(str(error)) from error
    if error := password_error(password, password):
        raise click.ClickException(error)
    db = get_db()
    try:
        with db:
            db.execute(
                "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                (email, generate_password_hash(password)),
            )
    except sqlite3.IntegrityError as error:
        raise click.ClickException("An account already uses this address.") from error
    click.echo(f"Created account for {email}.")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def rate_limited(scope, *subjects):
    """Count attempts against an IP limit first, then the optional account limit."""
    now = int(time.time())
    db = get_db()
    with db:
        db.execute("DELETE FROM rate_limits WHERE expires_at <= ?", (now,))
        for subject, limit in subjects:
            attempts = db.execute(
                """INSERT INTO rate_limits VALUES (?, ?, ?, 1)
                   ON CONFLICT (scope, subject) DO UPDATE
                   SET attempts = MIN(attempts + 1, ?)
                   RETURNING attempts""",
                (scope, digest(subject), now + RATE_WINDOW, limit + 1),
            ).fetchone()["attempts"]
            if attempts > limit:
                return True
    return False


def client_ip():
    return request.remote_addr or "unknown"


def reauthenticated(scope):
    if rate_limited(scope, (client_ip(), 50), (f"user:{g.user['id']}", 10)):
        flash("Too many attempts. Try again in 15 minutes.", "error")
        return False
    password = request.form.get("current_password", "")
    if len(password) > 128 or not check_password_hash(g.user["password_hash"], password):
        flash("The current password is incorrect.", "error")
        return False
    return True


def clear_account_links(db, user_id):
    db.execute("DELETE FROM pending_email_changes WHERE user_id = ?", (user_id,))
    db.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,))


def mail_available():
    return bool(current_app.config["SMTP_HOST"] and current_app.config["MAIL_FROM"])


def send_mail(recipient, subject, body):
    config = current_app.config
    message = EmailMessage()
    message["From"] = config["MAIL_FROM"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    address = (config["SMTP_HOST"], config["SMTP_PORT"])
    if config["SMTP_MODE"] == "ssl":
        connection = smtplib.SMTP_SSL(*address, context=context, timeout=5)
    else:
        connection = smtplib.SMTP(*address, timeout=5)
    with connection as smtp:
        if config["SMTP_MODE"] == "starttls":
            smtp.starttls(context=context)
        if config["SMTP_USER"]:
            smtp.login(config["SMTP_USER"], config["SMTP_PASSWORD"])
        smtp.send_message(message)


def send_notice(recipient, subject, body):
    if mail_available():
        try:
            send_mail(recipient, subject, body)
        except (OSError, smtplib.SMTPException) as error:
            current_app.logger.warning("Account email delivery failed: %s", type(error).__name__)


accounts = Blueprint("accounts", __name__)


@accounts.get("/")
def index():
    return render_template("index.html")


@accounts.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = submitted_email()
        if rate_limited("login", (client_ip(), 50), (f"email:{email}", 10)):
            return render_template("login.html", error="Too many attempts. Try again in 15 minutes."), 429
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        password = request.form.get("password", "")
        password_hash = user["password_hash"] if user else DUMMY_PASSWORD_HASH
        if len(password) <= 128 and check_password_hash(password_hash, password) and user:
            session.clear()
            session.permanent = True
            session.update(user=user["id"], auth_version=user["auth_version"])
            return redirect(url_for("accounts.user"), code=303)
        return render_template("login.html", error="The email or password is incorrect."), 401
    if g.user:
        return redirect(url_for("accounts.user"))
    return render_template("login.html")


@accounts.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("accounts.index"), code=303)


@accounts.get("/user")
def user():
    if g.user is None:
        return redirect(url_for("accounts.login"))
    return render_template("user.html")


@accounts.post("/user/reset-password")
def reset_password():
    if not reauthenticated("password-change"):
        return redirect(url_for("accounts.user"), code=303)
    password = request.form.get("new_password", "")
    if error := password_error(password, request.form.get("confirm_password", "")):
        flash(error, "error")
        return redirect(url_for("accounts.user"), code=303)

    db = get_db()
    with db:
        result = db.execute(
            """UPDATE users SET password_hash = ?, auth_version = auth_version + 1
               WHERE id = ? AND auth_version = ?""",
            (generate_password_hash(password), g.user["id"], g.user["auth_version"]),
        )
        if not result.rowcount:
            abort(409, "Your account changed. Sign in again.")
        clear_account_links(db, g.user["id"])
    session.clear()
    send_notice(g.user["email"], "Your password was changed",
                "Your account password was changed. Contact support if this wasn't you.")
    flash("Password changed. Sign in with your new password.", "success")
    return redirect(url_for("accounts.login"), code=303)


@accounts.post("/user/update-email")
def update_email():
    profile = url_for("accounts.user")
    if not reauthenticated("email-change"):
        return redirect(profile, code=303)
    email = submitted_email()
    if not email or email == g.user["email"]:
        flash("Enter a valid email address different from your current address.", "error")
        return redirect(profile, code=303)
    if not mail_available():
        flash("Email delivery is currently unavailable. Try again later.", "error")
        return redirect(profile, code=303)

    db = get_db()
    user_id = g.user["id"]
    current_token, new_token = secrets.token_urlsafe(), secrets.token_urlsafe()
    current_hash, new_hash = digest(current_token), digest(new_token)
    expires = int(time.time()) + LINK_LIFETIME
    with db:
        db.execute("BEGIN IMMEDIATE")
        account = db.execute("SELECT auth_version FROM users WHERE id = ?", (user_id,)).fetchone()
        if account is None or account["auth_version"] != g.user["auth_version"]:
            abort(409, "Your account changed. Sign in again.")
        if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            flash("That email address is unavailable.", "error")
            return redirect(profile, code=303)
        db.execute("DELETE FROM pending_email_changes WHERE expires_at <= ?", (int(time.time()),))
        db.execute(
            """INSERT INTO pending_email_changes VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (user_id) DO UPDATE SET email = excluded.email,
               current_token = excluded.current_token, new_token = excluded.new_token,
               expires_at = excluded.expires_at""",
            (user_id, email, current_hash, new_hash, expires),
        )
    try:
        for recipient, token in ((email, new_token), (g.user["email"], current_token)):
            link = current_app.config["APP_ORIGIN"] + url_for("accounts.confirm_email", token=token)
            send_mail(recipient, "Confirm your email change",
                      f"Confirm the change to {email} within 30 minutes:\n\n{link}\n\n"
                      "If you did not request this change, ignore this email.")
    except (OSError, smtplib.SMTPException) as error:
        with db:
            db.execute(
                """DELETE FROM pending_email_changes
                   WHERE user_id = ? AND (current_token = ? OR new_token = ?)""",
                (user_id, current_hash, new_hash),
            )
        current_app.logger.warning("Email change delivery failed: %s", type(error).__name__)
        flash("The confirmation emails could not be sent. Try again later.", "error")
    else:
        flash("Check both addresses and confirm the change within 30 minutes.", "success")
    return redirect(profile, code=303)


@accounts.route("/user/confirm-email/<token>", methods=["GET", "POST"])
def confirm_email(token):
    token_hash = digest(token)
    db = get_db()
    with db:
        if request.method == "POST":
            db.execute("BEGIN IMMEDIATE")
        change = db.execute(
            """SELECT * FROM pending_email_changes WHERE expires_at > ?
               AND (current_token = ? OR new_token = ?)""",
            (int(time.time()), token_hash, token_hash),
        ).fetchone()
        if change is None:
            return render_template("account_message.html", title="Email confirmation",
                                   message="This confirmation link is invalid or expired."), 400
        if request.method == "GET":
            return render_template("confirm_email.html", email=change["email"])

        user_id = change["user_id"]
        if change["current_token"] and change["new_token"]:
            db.execute(
                """UPDATE pending_email_changes SET
                   current_token = NULLIF(current_token, ?), new_token = NULLIF(new_token, ?)
                   WHERE user_id = ?""",
                (token_hash, token_hash, user_id),
            )
            message = "Address confirmed. Use the link sent to the other address to finish."
        else:
            try:
                db.execute(
                    "UPDATE users SET email = ?, auth_version = auth_version + 1 WHERE id = ?",
                    (change["email"], user_id),
                )
            except sqlite3.IntegrityError:
                db.execute("DELETE FROM pending_email_changes WHERE user_id = ?", (user_id,))
                return render_template("account_message.html", title="Email confirmation",
                                       message="That email address is no longer available."), 409
            clear_account_links(db, user_id)
            if session.get("user") == user_id:
                session.clear()
            message = "Email changed. Sign in with your new address."
    flash(message, "success")
    return redirect(url_for("accounts.index"), code=303)


def deliver_password_reset(app, email):
    try:
        with app.app_context():
            db = get_db()
            token = secrets.token_urlsafe()
            token_hash = digest(token)
            now = int(time.time())
            with db:
                db.execute("DELETE FROM password_resets WHERE expires_at <= ?", (now,))
                user = db.execute("SELECT id, email FROM users WHERE email = ?", (email,)).fetchone()
                if user is None:
                    return
                db.execute("INSERT INTO password_resets VALUES (?, ?, ?)",
                           (token_hash, user["id"], now + LINK_LIFETIME))
            path = app.url_map.bind("").build("accounts.recover_password", {"token": token})
            link = app.config["APP_ORIGIN"] + path
            try:
                send_mail(user["email"], "Reset your password",
                          f"Use this link within 30 minutes to reset your password:\n\n{link}\n\n"
                          "If you did not request a reset, ignore this email.")
            except (OSError, smtplib.SMTPException) as error:
                with db:
                    db.execute("DELETE FROM password_resets WHERE token_hash = ?", (token_hash,))
                app.logger.warning("Password reset delivery failed: %s", type(error).__name__)
    except Exception:
        app.logger.exception("Password reset job failed")
    finally:
        app.extensions["recovery_slots"].release()


@accounts.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        if not mail_available():
            return render_template("forgot_password.html",
                                   error="Email delivery is currently unavailable."), 503
        email = submitted_email()
        if email is None:
            return render_template("forgot_password.html", error="Enter a valid email address."), 400
        if not rate_limited("recovery", (client_ip(), 20), (f"email:{email}", 3)):
            app = current_app._get_current_object()
            if app.extensions["recovery_slots"].acquire(blocking=False):
                app.extensions["recovery_executor"].submit(deliver_password_reset, app, email)
        flash("If an account uses that address, a password reset link will be sent.", "success")
        return redirect(url_for("accounts.forgot_password"), code=303)
    return render_template("forgot_password.html")


@accounts.route("/reset-password/<token>", methods=["GET", "POST"])
def recover_password(token):
    if request.method == "POST" and rate_limited("recovery-submit", (client_ip(), 20)):
        abort(429)
    db = get_db()
    token_hash = digest(token)
    reset = db.execute(
        """SELECT users.* FROM password_resets JOIN users ON users.id = password_resets.user_id
           WHERE token_hash = ? AND expires_at > ?""",
        (token_hash, int(time.time())),
    ).fetchone()
    invalid = "This password reset link is invalid or expired. Request a new link."
    if reset is None:
        return render_template("account_message.html", title="Reset password", message=invalid), 400
    if request.method == "GET":
        return render_template("reset_password.html")
    password = request.form.get("new_password", "")
    if error := password_error(password, request.form.get("confirm_password", "")):
        return render_template("reset_password.html", error=error), 400

    password_hash = generate_password_hash(password)
    with db:
        result = db.execute(
            """UPDATE users SET password_hash = ?, auth_version = auth_version + 1
               WHERE id = ? AND auth_version = ? AND EXISTS (
                   SELECT 1 FROM password_resets WHERE token_hash = ? AND expires_at > ?
               )""",
            (password_hash, reset["id"], reset["auth_version"], token_hash, int(time.time())),
        )
        if not result.rowcount:
            return render_template("account_message.html", title="Reset password", message=invalid), 400
        clear_account_links(db, reset["id"])
    session.clear()
    send_notice(reset["email"], "Your password was reset",
                "Your account password was reset. Contact support if this wasn't you.")
    flash("Password reset. Sign in with your new password.", "success")
    return redirect(url_for("accounts.login"), code=303)


if __name__ == "__main__":
    create_app().run()

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from datetime import timedelta
from pathlib import Path

import click
from email_validator import EmailNotValidError, validate_email
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from account_mail import register_mail_command


app = Flask(__name__)
app.config.from_mapping(
    SECRET_KEY=os.environ.get("SECRET_KEY"),
    DATABASE=Path(app.instance_path) / "accounts.sqlite3",
    PUBLIC_ORIGIN=os.environ.get("PUBLIC_ORIGIN", "http://127.0.0.1:5000").rstrip("/"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    MAX_CONTENT_LENGTH=16 * 1024,
)
app.config["SESSION_COOKIE_SECURE"] = app.config["PUBLIC_ORIGIN"].startswith("https://")
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def normalized_email(value):
    try:
        email = validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False)
    except EmailNotValidError:
        return None
    return email.ascii_email.lower()


def password_error(password):
    if not 15 <= len(password) <= 128:
        return "Use a password between 15 and 128 characters."
    return None


@app.cli.command("init-db")
def init_db():
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    with app.open_resource("schema.sql") as schema, get_db() as db:
        db.executescript(schema.read().decode("utf-8"))
    click.echo("Account database initialized.")


@app.cli.command("create-user")
@click.argument("email")
@click.password_option()
def create_user(email, password):
    """Create an account for an email address the operator has verified."""
    email = normalized_email(email)
    if email is None:
        raise click.ClickException("Enter a valid email address.")
    if error := password_error(password):
        raise click.ClickException(error)
    try:
        with get_db() as db:
            db.execute(
                "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                (email, generate_password_hash(password)),
            )
    except sqlite3.IntegrityError as exc:
        raise click.ClickException("That email address is already in use.") from exc
    click.echo(f"Created {email}.")


def rate_limited(scope, subject, limit, window):
    now = int(time.time())
    expires_at = now - now % window + window
    with get_db() as db:
        db.execute("DELETE FROM rate_limits WHERE expires_at <= ?", (now,))
        attempts = db.execute(
            """INSERT INTO rate_limits (scope, subject, expires_at, attempts)
               VALUES (?, ?, ?, 1)
               ON CONFLICT (scope, subject, expires_at) DO UPDATE SET attempts = attempts + 1
               RETURNING attempts""",
            (scope, subject, expires_at),
        ).fetchone()["attempts"]
    return attempts > limit


def token_signature(mail_id):
    return hmac.new(
        app.secret_key.encode(), f"account-mail:{mail_id}".encode(), hashlib.sha256,
    ).hexdigest()


def queue_mail(db, kind, recipient, user=None, lifetime=1800):
    db.execute(
        """INSERT INTO account_mail (id, kind, recipient, user_id, version, expires_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            secrets.token_hex(16), kind, recipient, user["id"] if user else None,
            user["version"] if user else None, int(time.time()) + lifetime,
        ),
    )


register_mail_command(app, get_db, token_signature)


def action_token(token, kind):
    mail_id, _, signature = token.partition(".")
    if len(mail_id) != 32 or not hmac.compare_digest(token_signature(mail_id).encode(), signature.encode()):
        abort(404)
    action = get_db().execute(
        """SELECT m.recipient, m.expires_at, u.id, u.version, u.email
           FROM account_mail AS m JOIN users AS u ON u.id = m.user_id
           WHERE m.id = ? AND m.kind = ? AND m.expires_at > ? AND u.version = m.version""",
        (mail_id, kind, int(time.time())),
    ).fetchone()
    if action is None:
        abort(404)
    return action


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def load_user_and_check_csrf():
    if not app.secret_key:
        raise RuntimeError("Set SECRET_KEY before starting the application.")
    if request.method == "POST":
        supplied = request.form.get("csrf_token", "").encode()
        expected = session.get("csrf_token", "").encode()
        if not expected or not hmac.compare_digest(supplied, expected):
            abort(400, "The form expired. Reload the page and submit it again.")
    g.user = None
    if "user_id" in session:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND version = ?",
            (session["user_id"], session["version"]),
        ).fetchone()
        if g.user is None:
            session.clear()


@app.after_request
def protect_account_pages(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
    return response


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=("GET", "POST"))
def login():
    if g.user is not None:
        return redirect(url_for("user"))
    if request.method == "POST":
        if rate_limited("login-ip", request.remote_addr or "", 20, 900):
            abort(429)
        email = normalized_email(request.form.get("email", ""))
        user_row = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        password = request.form.get("password", "")
        stored_hash = user_row["password_hash"] if user_row else DUMMY_PASSWORD_HASH
        if len(password) <= 128 and check_password_hash(stored_hash, password) and user_row:
            session.clear()
            session.permanent = True
            session["user_id"] = user_row["id"]
            session["version"] = user_row["version"]
            return redirect(url_for("user"))
        return render_template("account_form.html", form="login", error="Invalid email or password."), 401
    return render_template("account_form.html", form="login")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if g.user is None:
        return redirect(url_for("login"))
    return render_template("user.html")


def current_password_valid():
    if rate_limited("account-password", str(g.user["id"]), 10, 900):
        abort(429)
    password = request.form.get("current_password", "")
    return len(password) <= 128 and check_password_hash(g.user["password_hash"], password)


@app.route("/user/update-email", methods=("GET", "POST"))
def update_mail():
    if g.user is None:
        return redirect(url_for("login"))
    if request.method == "GET":
        return render_template("account_form.html", form="email")
    if not current_password_valid():
        return render_template("account_form.html", form="email", error="Current password is incorrect."), 400
    email = normalized_email(request.form.get("email", ""))
    if email is None or email == g.user["email"]:
        return render_template("account_form.html", form="email", error="Enter a different, valid email address."), 400
    with get_db() as db:
        if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            return render_template("account_form.html", form="email", error="That email address is unavailable."), 400
        queue_mail(db, "confirm_email", email, g.user)
    flash("Check your new email address for a confirmation link.")
    return redirect(url_for("user"))


@app.route("/user/confirm-email/<token>", methods=("GET", "POST"))
def confirm_email(token):
    action = action_token(token, "confirm_email")
    if request.method == "GET":
        return render_template("account_form.html", form="confirm_email", email=action["recipient"])
    try:
        with get_db() as db:
            changed = db.execute(
                """UPDATE users SET email = ?, version = version + 1
                   WHERE id = ? AND version = ? AND ? > unixepoch()""",
                (action["recipient"], action["id"], action["version"], action["expires_at"]),
            ).rowcount
            if not changed:
                abort(404)
            queue_mail(db, "email_changed", action["email"], lifetime=86400)
    except sqlite3.IntegrityError:
        return render_template(
            "account_form.html", form="confirm_email", email=action["recipient"],
            error="That email address is unavailable.",
        ), 409
    if session.get("user_id") == action["id"]:
        session.clear()
    flash("Email updated. Sign in with your new email address.")
    return redirect(url_for("index"))


def save_password(user_row, form, expires_at=None):
    password = request.form.get("password", "")
    error = password_error(password)
    if not error and password != request.form.get("confirm_password"):
        error = "The new passwords do not match."
    if error:
        return render_template("account_form.html", form=form, error=error), 400
    password_hash = generate_password_hash(password)
    with get_db() as db:
        changed = db.execute(
            """UPDATE users SET password_hash = ?, version = version + 1
               WHERE id = ? AND version = ? AND (? IS NULL OR ? > unixepoch())""",
            (password_hash, user_row["id"], user_row["version"], expires_at, expires_at),
        ).rowcount
        if not changed:
            abort(409)
        queue_mail(db, "password_changed", user_row["email"], lifetime=86400)
    if session.get("user_id") == user_row["id"]:
        session.clear()
    flash("Password updated. Sign in with your new password.")
    return redirect(url_for("index"))


@app.route("/user/reset-password", methods=("GET", "POST"))
def reset_password():
    if g.user is None:
        return redirect(url_for("login"))
    if request.method == "GET":
        return render_template("account_form.html", form="change_password")
    if not current_password_valid():
        return render_template(
            "account_form.html", form="change_password", error="Current password is incorrect.",
        ), 400
    return save_password(g.user, "change_password")


@app.route("/forgot-password", methods=("GET", "POST"))
def forgot_password():
    if request.method == "GET":
        return render_template("account_form.html", form="forgot_password")
    email = normalized_email(request.form.get("email", ""))
    if not rate_limited("recovery-ip", request.remote_addr or "", 10, 900) and email:
        subject = hashlib.sha256(email.encode()).hexdigest()
        if not rate_limited("recovery-email", subject, 3, 900):
            with get_db() as db:
                db.execute(
                    """INSERT INTO account_mail (id, kind, recipient, user_id, version, expires_at)
                       SELECT ?, 'recover_password', email, id, version, ?
                       FROM users WHERE email = ?""",
                    (secrets.token_hex(16), int(time.time()) + 1800, email),
                )
    flash("If an account exists for that address, a password reset link will be sent.")
    return redirect(url_for("forgot_password"))


@app.route("/user/reset-password/<token>", methods=("GET", "POST"))
def recover_password(token):
    action = action_token(token, "recover_password")
    if request.method == "GET":
        return render_template("account_form.html", form="recover_password")
    return save_password(action, "recover_password", expires_at=action["expires_at"])


if __name__ == "__main__":
    app.run()

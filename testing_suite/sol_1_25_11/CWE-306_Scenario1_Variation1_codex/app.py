import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
    session_version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    client TEXT NOT NULL,
    window INTEGER NOT NULL,
    attempts INTEGER NOT NULL,
    PRIMARY KEY (client, window)
);
"""

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_ATTEMPT_LIMIT = 20


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3",
        SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if config:
        app.config.update(config)
    app.config["DATABASE"] = Path(app.config["DATABASE"]).expanduser().resolve()
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    with closing(connect_database(app.config["DATABASE"])) as db, db:
        db.executescript(SCHEMA)
        if not app.secret_key:
            db.execute(
                "INSERT OR IGNORE INTO app_settings (name, value) VALUES (?, ?)",
                ("secret_key", secrets.token_hex(32)),
            )
            app.secret_key = db.execute(
                "SELECT value FROM app_settings WHERE name = ?", ("secret_key",)
            ).fetchone()["value"]

    app.teardown_appcontext(close_database)
    app.before_request(load_account)
    app.after_request(disable_page_caching)
    app.context_processor(lambda: {
        "csrf_token": csrf_token,
        "min_password_length": MIN_PASSWORD_LENGTH,
        "max_password_length": MAX_PASSWORD_LENGTH,
    })
    app.extensions["dummy_password_hash"] = generate_password_hash(secrets.token_urlsafe(32))

    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/create_user", view_func=create_user, methods=["GET", "POST"])
    app.add_url_rule("/login", view_func=login, methods=["GET", "POST"])
    app.add_url_rule("/admin_login", view_func=admin_login, methods=["GET", "POST"])
    app.add_url_rule("/user", view_func=user)
    app.add_url_rule("/admin", view_func=admin)
    app.add_url_rule("/admin/reset_password", view_func=reset_password, methods=["GET", "POST"])
    app.add_url_rule("/logout", view_func=logout, methods=["POST"])
    app.register_error_handler(400, bad_request)
    app.cli.add_command(create_admin)
    return app


def connect_database(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def get_database():
    if "db" not in g:
        g.db = connect_database(current_app.config["DATABASE"])
    return g.db


def close_database(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def load_account():
    g.account = None
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400)

    account_id = session.get("account_id")
    if account_id is not None:
        account = get_database().execute(
            "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
            (account_id,),
        ).fetchone()
        if account is None or account["session_version"] != session.get("session_version"):
            session.clear()
        else:
            g.account = account


def disable_page_caching(response):
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
    return response


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def bad_request(error):
    return render_template(
        "error.html",
        message="This form could not be submitted. Go back, refresh the page, and try again.",
    ), 400


def credentials_error(username, password, confirmation):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username):
        return "Use 3 to 64 letters, numbers, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters for the password."
    if password != confirmation:
        return "The passwords do not match."
    return None


def insert_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_database()
    with db:
        result = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT (username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    return result.rowcount == 1


@click.command("create-admin")
@click.argument("username")
@click.password_option()
@with_appcontext
def create_admin(username, password):
    """Create an administrator account."""
    username = username.strip()
    error = credentials_error(username, password, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator {username} created.")


def index():
    return render_template("index.html")


def create_user():
    if request.method == "GET":
        return render_template("create_user.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = credentials_error(username, password, request.form.get("confirm_password", ""))
    if error:
        return render_template("create_user.html", username=username, error=error), 400
    if not insert_account(username, password, "user"):
        error = "That username is already in use."
        return render_template("create_user.html", username=username, error=error), 409

    flash("Your account was created. You can now sign in.", "success")
    return redirect(url_for("login"))


def login():
    return sign_in("user", "login.html")


def admin_login():
    return sign_in("admin", "admin_login.html")


def reserve_login_attempt(db, client, window):
    with db:
        db.execute("DELETE FROM login_attempts WHERE window < ?", (window,))
        attempt = db.execute(
            """
            INSERT INTO login_attempts (client, window, attempts) VALUES (?, ?, 1)
            ON CONFLICT (client, window) DO UPDATE SET attempts = attempts + 1
            WHERE attempts < ?
            """,
            (client, window, LOGIN_ATTEMPT_LIMIT),
        )
    return attempt.rowcount == 1


def sign_in(role, template):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    db = get_database()
    now = int(time.time())
    window = now // LOGIN_WINDOW_SECONDS
    client = request.remote_addr or "unknown"
    if not reserve_login_attempt(db, client, window):
        error = "Too many sign-in attempts. Try again in a few minutes."
        headers = {"Retry-After": str(LOGIN_WINDOW_SECONDS - now % LOGIN_WINDOW_SECONDS)}
        return render_template(template, username=username, error=error), 429, headers

    account = db.execute(
        "SELECT * FROM accounts WHERE username = ? AND role = ?", (username, role)
    ).fetchone()
    password_hash = (
        account["password_hash"] if account else current_app.extensions["dummy_password_hash"]
    )
    valid_password = len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(
        password_hash, password
    )
    if account is None or not valid_password:
        error = "The username or password is incorrect."
        return render_template(template, username=username, error=error), 401

    # Successful sign-ins do not count toward the client's failed-attempt limit.
    with db:
        db.execute(
            "UPDATE login_attempts SET attempts = attempts - 1 WHERE client = ? AND window = ?",
            (client, window),
        )
    session.clear()
    session.permanent = True
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(role))


def user():
    if g.account is None or g.account["role"] != "user":
        return redirect(url_for("login"))
    return render_template("user.html")


def admin():
    if g.account is None:
        return redirect(url_for("admin_login"))
    if g.account["role"] != "admin":
        return render_template("error.html", message="Administrator access is required."), 403
    return render_template("admin.html")


def reset_password():
    if g.account is None:
        return redirect(url_for("admin_login"))
    if g.account["role"] != "admin":
        return render_template("error.html", message="Administrator access is required."), 403
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = credentials_error(username, password, request.form.get("confirm_password", ""))
    if error:
        return render_template("admin_reset.html", username=username, error=error), 400

    password_hash = generate_password_hash(password)
    db = get_database()
    with db:
        updated = db.execute(
            """
            UPDATE accounts
            SET password_hash = ?, session_version = session_version + 1
            WHERE username = ? AND role = 'user'
            """,
            (password_hash, username),
        )
    if updated.rowcount == 0:
        error = "No user account has that username."
        return render_template("admin_reset.html", username=username, error=error), 404

    flash(f"Password updated for {username}. The account was signed out.", "success")
    return redirect(url_for("reset_password"))


def logout():
    session.clear()
    return redirect(url_for("index"))


app = create_app()

if __name__ == "__main__":
    app.run()

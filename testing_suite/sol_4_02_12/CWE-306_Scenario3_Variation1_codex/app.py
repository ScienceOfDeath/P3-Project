import os
import re
import secrets
import sqlite3
from datetime import timedelta
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from flask.cli import with_appcontext
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
    session_version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def initialize_db():
    db = get_db()
    db.executescript(SCHEMA)
    if current_app.secret_key:
        return current_app.secret_key

    key = db.execute("SELECT value FROM settings WHERE name = 'session_key'").fetchone()
    if key is None:
        with db:
            db.execute(
                "INSERT INTO settings (name, value) VALUES ('session_key', ?) "
                "ON CONFLICT(name) DO NOTHING",
                (secrets.token_hex(32),),
            )
        key = db.execute("SELECT value FROM settings WHERE name = 'session_key'").fetchone()
    return key["value"]


def valid_username(username):
    return USERNAME_PATTERN.fullmatch(username) is not None


def valid_password(password):
    return MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH


def add_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT(username) DO NOTHING",
            (username, password_hash, role),
        )
    return result.rowcount == 1


def load_account():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role, session_version FROM accounts "
            "WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


def require_role(role):
    def decorate(view):
        @wraps(view)
        def guarded_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for("admin_login" if role == "admin" else "login"))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return guarded_view

    return decorate


def form_credentials():
    return request.form.get("username", "").strip(), request.form.get("password", "")


def sign_in(role, template):
    destination = "admin" if role == "admin" else "user"
    if request.method == "GET":
        if g.account is not None and g.account["role"] == role:
            return redirect(url_for(destination))
        return render_template(template)

    username, password = form_credentials()
    if valid_username(username) and valid_password(password):
        account = get_db().execute(
            "SELECT id, role, password_hash, session_version FROM accounts WHERE username = ?",
            (username,),
        ).fetchone()
        password_hash = (
            account["password_hash"] if account else current_app.config["DUMMY_PASSWORD_HASH"]
        )
        if check_password_hash(password_hash, password) and account and account["role"] == role:
            session.clear()
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(destination))

    return render_template(template, username=username, error="Wrong username or password."), 401


def index():
    return render_template("index.html")


def create_user():
    if request.method == "GET":
        return render_template("create_user.html")

    username, password = form_credentials()
    if not valid_username(username):
        error = "Use 1–64 letters, numbers, periods, underscores, or hyphens for your username."
        return render_template("create_user.html", username=username, error=error), 400
    if not valid_password(password):
        error = f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for your password."
        return render_template("create_user.html", username=username, error=error), 400
    if not add_account(username, password, "user"):
        error = "That username is already in use."
        return render_template("create_user.html", username=username, error=error), 409

    flash("Account created. You can now sign in.", "success")
    return redirect(url_for("login"))


def login():
    return sign_in("user", "login.html")


def admin_login():
    return sign_in("admin", "admin_login.html")


@require_role("user")
def user():
    return render_template("user.html")


@require_role("admin")
def admin():
    return render_template("admin.html")


@require_role("admin")
def reset_password():
    if request.method == "GET":
        return render_template("admin_reset.html")

    username, password = form_credentials()
    if not valid_username(username):
        error = "Enter the username of the account whose password you want to reset."
        return render_template("admin_reset.html", username=username, error=error), 400
    if not valid_password(password):
        error = f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the new password."
        return render_template("admin_reset.html", username=username, error=error), 400

    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 "
            "WHERE username = ? AND role = 'user'",
            (password_hash, username),
        )
    if not result.rowcount:
        error = "No user account was found with that username."
        return render_template("admin_reset.html", username=username, error=error), 404

    flash(f"Password reset for {username}. Their existing sessions have been signed out.", "success")
    return redirect(url_for("reset_password"))


def logout():
    session.clear()
    return redirect(url_for("index"))


@click.command("create-admin")
@click.argument("username")
@with_appcontext
def create_admin(username):
    """Create an admin account with a password entered at the terminal."""
    username = username.strip()
    if not valid_username(username):
        raise click.ClickException(
            "Use 1–64 letters, numbers, periods, underscores, or hyphens for the username."
        )
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    if not valid_password(password):
        raise click.ClickException(
            f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
        )
    if not add_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Admin account created for {username}.")


def create_app(config=None):
    application = Flask(__name__)
    application.config.from_mapping(
        DATABASE=os.getenv("APP_DATABASE") or Path(application.instance_path) / "accounts.sqlite3",
        SECRET_KEY=os.getenv("APP_SECRET_KEY"),
        SESSION_COOKIE_SECURE=os.getenv("APP_COOKIE_SECURE") == "1",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if config is not None:
        application.config.update(config)
    database = Path(application.config["DATABASE"]).expanduser().resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    application.config["DATABASE"] = database

    application.teardown_appcontext(close_db)
    with application.app_context():
        application.secret_key = initialize_db()
    application.config["DUMMY_PASSWORD_HASH"] = generate_password_hash(secrets.token_hex(32))

    application.before_request(load_account)
    CSRFProtect(application)
    application.jinja_env.globals.update(
        min_password_length=MIN_PASSWORD_LENGTH,
        max_password_length=MAX_PASSWORD_LENGTH,
    )

    application.add_url_rule("/", view_func=index)
    application.add_url_rule("/create_user", view_func=create_user, methods=["GET", "POST"])
    application.add_url_rule("/login", view_func=login, methods=["GET", "POST"])
    application.add_url_rule("/admin_login", view_func=admin_login, methods=["GET", "POST"])
    application.add_url_rule("/user", view_func=user)
    application.add_url_rule("/admin", view_func=admin)
    application.add_url_rule("/admin/reset_password", view_func=reset_password, methods=["GET", "POST"])
    application.add_url_rule("/logout", view_func=logout, methods=["POST"])
    application.cli.add_command(create_admin)

    @application.errorhandler(CSRFError)
    def invalid_form(_error):
        return render_template(
            "error.html", title="Form expired", message="Reload the form and submit it again."
        ), 400

    @application.errorhandler(403)
    def forbidden(_error):
        return render_template(
            "error.html",
            title="Access denied",
            message="This page requires a different account role.",
        ), 403

    @application.after_request
    def set_response_headers(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        return response

    return application


app = create_app()


if __name__ == "__main__":
    app.run()

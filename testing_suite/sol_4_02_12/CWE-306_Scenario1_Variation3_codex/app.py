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


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,32}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
csrf = CSRFProtect()

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
    session_version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def create_app():
    app = Flask(__name__, instance_relative_config=True)
    data_dir = Path(os.environ.get("APP_DATA_DIR") or app.instance_path).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    app.config.from_mapping(
        DATABASE=data_dir / "accounts.sqlite3",
        MAX_CONTENT_LENGTH=16 * 1024,
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
        MIN_PASSWORD_LENGTH=MIN_PASSWORD_LENGTH,
        MAX_PASSWORD_LENGTH=MAX_PASSWORD_LENGTH,
    )

    app.teardown_appcontext(close_db)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        secret_key = os.environ.get("APP_SECRET_KEY")
        if not secret_key:
            stored_key = db.execute(
                "SELECT value FROM app_settings WHERE name = 'secret_key'"
            ).fetchone()
            if stored_key is None:
                with db:
                    db.execute(
                        "INSERT INTO app_settings (name, value) VALUES ('secret_key', ?) "
                        "ON CONFLICT(name) DO NOTHING",
                        (secrets.token_hex(32),),
                    )
                stored_key = db.execute(
                    "SELECT value FROM app_settings WHERE name = 'secret_key'"
                ).fetchone()
            secret_key = stored_key["value"]
        app.config["SECRET_KEY"] = secret_key

    csrf.init_app(app)

    @app.before_request
    def load_account():
        g.account = None
        account_id = session.get("account_id")
        if account_id is None:
            return

        account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (account_id, session.get("session_version")),
        ).fetchone()
        if account is None:
            session.clear()
            return
        g.account = account

    @app.after_request
    def prevent_account_page_caching(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(CSRFError)
    def invalid_form(error):
        return render_template(
            "error.html",
            title="Form expired or invalid",
            message="Open the form again and submit it from the site.",
        ), 400

    @app.errorhandler(403)
    def forbidden(error):
        return render_template(
            "error.html",
            title="Access denied",
            message="This page requires a different account role.",
        ), 403

    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/create_user", view_func=create_user, methods=["GET", "POST"])
    app.add_url_rule("/login", view_func=login, methods=["GET", "POST"])
    app.add_url_rule("/user", view_func=user)
    app.add_url_rule("/admin_login", view_func=admin_login, methods=["GET", "POST"])
    app.add_url_rule("/admin", view_func=admin)
    app.add_url_rule("/reset_password", view_func=reset_password, methods=["GET", "POST"])
    app.add_url_rule("/logout", view_func=logout, methods=["POST"])
    app.cli.add_command(create_admin)
    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 32 letters, numbers, periods, underscores, or hyphens for the username."
    return validate_password(password)


def validate_password(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password with {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
    return None


def insert_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT(username) DO NOTHING",
            (username, password_hash, role),
        )
    return result.rowcount == 1


@click.command("create-admin")
@click.argument("username")
@with_appcontext
def create_admin(username):
    """Create an administrator account."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator '{username}' created.")


def require_role(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for("admin_login" if role == "admin" else "login"))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return protected_view

    return decorate


def index():
    return render_template("index.html")


def create_user():
    if request.method == "GET":
        return render_template("create_user.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = validate_credentials(username, password)
    if error:
        return render_template("create_user.html", username=username, error=error), 400
    if not insert_account(username, password, "user"):
        return render_template(
            "create_user.html", username=username, error="That username is already in use."
        ), 409

    flash("Account created. Sign in with your new credentials.")
    return redirect(url_for("login"), code=303)


def sign_in(role, template):
    if request.method == "GET":
        if g.account is not None and g.account["role"] == role:
            return redirect(url_for(role))
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    if (
        account is None
        or len(password) > MAX_PASSWORD_LENGTH
        or not check_password_hash(account["password_hash"], password)
    ):
        return render_template(template, username=username, error="Invalid username or password."), 401

    session.clear()
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    session.permanent = True
    return redirect(url_for(role), code=303)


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
        return render_template("reset_panel.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = validate_credentials(username, password)
    if error:
        return render_template("reset_panel.html", username=username, error=error), 400

    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            "UPDATE accounts "
            "SET password_hash = ?, session_version = session_version + 1 "
            "WHERE username = ? AND role = 'user'",
            (password_hash, username),
        )
    if result.rowcount != 1:
        return render_template("reset_panel.html", username=username, error="User account not found."), 404

    flash(f"Password reset for {username}. Their existing sessions have been signed out.")
    return redirect(url_for("reset_password"), code=303)


def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


app = create_app()

if __name__ == "__main__":
    app.run()

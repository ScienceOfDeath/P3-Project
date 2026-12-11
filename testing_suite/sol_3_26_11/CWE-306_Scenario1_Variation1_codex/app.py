import os
import re
import secrets
import sqlite3
from datetime import timedelta
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request,
    session, url_for,
)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,32}")
USERNAME_HELP = "Use 3–32 letters, numbers, periods, underscores, or hyphens."
PASSWORD_HELP = "Use 12–128 characters."


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error=None):
    database = g.pop("db", None)
    if database is not None:
        database.close()


def initialize_database():
    Path(current_app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    database = get_db()
    with database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                session_version INTEGER NOT NULL DEFAULT 0
            )
        """)
        database.execute("""
            CREATE TABLE IF NOT EXISTS app_settings (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        database.execute("""
            INSERT INTO app_settings (name, value) VALUES ('session_key', ?)
            ON CONFLICT (name) DO NOTHING
        """, (secrets.token_hex(32),))
        return database.execute(
            "SELECT value FROM app_settings WHERE name = 'session_key'"
        ).fetchone()["value"]


def credentials_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return USERNAME_HELP
    if not 12 <= len(password) <= 128:
        return "Use 12–128 characters for the password."
    return None


def insert_account(username, password, role):
    password_hash = generate_password_hash(password)
    database = get_db()
    with database:
        result = database.execute("""
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT (username) DO NOTHING
        """, (username, password_hash, role))
    return result.rowcount == 1


def role_required(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for(login_endpoint))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return protected_view
    return decorate


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def load_account_and_verify_csrf():
    g.account = None
    if "account_id" in session:
        account = get_db().execute("""
            SELECT id, username, role, session_version FROM accounts WHERE id = ?
        """, (session["account_id"],)).fetchone()
        if account and account["session_version"] == session.get("session_version"):
            g.account = account
        else:
            session.clear()

    if request.method == "POST" and request.endpoint is not None:
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, description="This form has expired. Open it again and try once more.")


def auth_response(response):
    if request.endpoint not in (None, "static"):
        response.headers["Cache-Control"] = "no-store"
    return response


def error_page(error):
    return render_template("error.html", title=error.name, message=error.description), error.code


@click.command("create-admin")
@click.argument("username")
@click.password_option()
@with_appcontext
def create_admin(username, password):
    """Create an administrator account."""
    username = username.strip()
    error = credentials_error(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator {username} created.")


def index():
    return render_template("index.html")


def create_user():
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = credentials_error(username, password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        if not insert_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already in use.", username=username
            ), 409
        flash("Account created. You can now sign in.")
        return redirect(url_for("login"), code=303)
    return render_template("create_user.html", username=username)


@role_required("user", "login")
def user():
    return render_template("user.html")


@role_required("admin", "admin_login")
def admin():
    return render_template("admin.html")


def login_form(role, dashboard):
    title = "Admin login" if role == "admin" else "User login"
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute("""
            SELECT id, password_hash, session_version FROM accounts
            WHERE username = ? AND role = ?
        """, (username, role)).fetchone()
        if 0 < len(password) <= 128:
            stored_hash = account["password_hash"] if account else current_app.config["DUMMY_HASH"]
            if check_password_hash(stored_hash, password) and account:
                session.clear()
                session.permanent = True
                session["account_id"] = account["id"]
                session["session_version"] = account["session_version"]
                return redirect(url_for(dashboard), code=303)
        return render_template(
            "login.html", title=title, username=username, error="Incorrect username or password."
        ), 401
    return render_template("login.html", title=title, username=username)


def login():
    return login_form("user", "user")


def admin_login():
    return login_form("admin", "admin")


@role_required("admin", "admin_login")
def reset_password():
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = credentials_error(username, password)
        if error:
            return render_template("admin_reset.html", error=error, username=username), 400
        password_hash = generate_password_hash(password)
        database = get_db()
        with database:
            result = database.execute("""
                UPDATE accounts SET password_hash = ?, session_version = session_version + 1
                WHERE username = ? AND role = 'user'
            """, (password_hash, username))
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", error="No user account matches that username.", username=username
            ), 404
        flash(f"Password reset for {username}. Their existing sessions have ended.")
        return redirect(url_for("reset_password"), code=303)
    return render_template("admin_reset.html", username=username)


def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


def create_app():
    app = Flask(__name__)
    database_path = os.environ.get("APP_DATABASE")
    app.config.update(
        DATABASE=Path(database_path).resolve() if database_path else Path(app.instance_path) / "accounts.sqlite3",
        MAX_CONTENT_LENGTH=16 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        DUMMY_HASH=generate_password_hash(secrets.token_hex(32)),
    )
    app.teardown_appcontext(close_db)
    with app.app_context():
        app.secret_key = initialize_database()

    app.before_request(load_account_and_verify_csrf)
    app.after_request(auth_response)
    app.jinja_env.globals.update(
        csrf_token=csrf_token, username_help=USERNAME_HELP, password_help=PASSWORD_HELP
    )
    for code in (400, 403, 404, 405, 413):
        app.register_error_handler(code, error_page)
    app.cli.add_command(create_admin)
    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/create_user", view_func=create_user, methods=["GET", "POST"])
    app.add_url_rule("/login", view_func=login, methods=["GET", "POST"])
    app.add_url_rule("/admin_login", view_func=admin_login, methods=["GET", "POST"])
    app.add_url_rule("/user", view_func=user)
    app.add_url_rule("/admin", view_func=admin)
    app.add_url_rule("/admin/reset_password", view_func=reset_password, methods=["GET", "POST"])
    app.add_url_rule("/logout", view_func=logout, methods=["POST"])
    return app


app = create_app()

if __name__ == "__main__":
    app.run()

import os
import re
import secrets
import sqlite3
from contextlib import closing
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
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


def create_app():
    app = Flask(__name__, instance_relative_config=True)
    database = Path(os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3")
    database = database.expanduser().resolve()
    app.config.from_mapping(
        DATABASE=database,
        SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIE") == "1",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
    )

    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.executescript(SCHEMA)
        if not app.secret_key:
            connection.execute(
                "INSERT OR IGNORE INTO settings (name, value) VALUES ('session_key', ?)",
                (secrets.token_hex(32),),
            )
            app.secret_key = connection.execute(
                "SELECT value FROM settings WHERE name = 'session_key'"
            ).fetchone()[0]

    @app.teardown_appcontext
    def close_database(exception):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.before_request
    def load_account_and_check_csrf():
        if request.method == "POST":
            expected = session.get("csrf_token")
            submitted = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
                abort(400, description="This form has expired. Reload the page and try again.")

        g.account = None
        account_id = session.get("account_id")
        if account_id is not None:
            account = get_db().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
            if account is not None and account["session_version"] == session.get("session_version"):
                g.account = account
            else:
                session.clear()

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.cache_control.no_store = True
        return response

    @app.context_processor
    def form_helpers():
        return {
            "csrf_token": csrf_token,
            "password_min_length": PASSWORD_MIN_LENGTH,
            "password_max_length": PASSWORD_MAX_LENGTH,
        }

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "GET":
            return render_template("create_user.html")
        username, password = credentials()
        error = validate_credentials(username, password)
        if error:
            return render_template("create_user.html", username=username, error=error), 400
        if not insert_account(username, password, "user"):
            return render_template(
                "create_user.html", username=username, error="That username is already in use.",
            ), 409
        flash("Your account is ready. Sign in with your new password.")
        return redirect(url_for("login"), code=303)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin")

    @app.get("/user")
    @role_required("user", "login")
    def user():
        return render_template("user.html")

    @app.get("/admin")
    @role_required("admin", "admin_login")
    def admin():
        return render_template("admin.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @role_required("admin", "admin_login")
    def reset_password():
        if request.method == "GET":
            return render_template("admin_reset.html")
        username, password = credentials()
        error = validate_credentials(username, password)
        if error:
            return render_template("admin_reset.html", username=username, error=error), 400

        password_hash = generate_password_hash(password)
        connection = get_db()
        with connection:
            result = connection.execute(
                """UPDATE accounts
                   SET password_hash = ?, session_version = session_version + 1
                   WHERE username = ? AND role = 'user'""",
                (password_hash, username),
            )
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", username=username, error="No user account has that username.",
            ), 404

        flash(f"Password updated for {username}.")
        return redirect(url_for("reset_password"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin(username, password):
        """Create an administrator account."""
        username = username.strip()
        error = validate_credentials(username, password)
        if error:
            raise click.ClickException(error)
        if not insert_account(username, password, "admin"):
            raise click.ClickException("That username is already in use.")
        click.echo(f"Administrator account created for {username}.")

    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def credentials():
    return request.form.get("username", "").strip(), request.form.get("password", "")


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 64 letters, numbers, dots, underscores or hyphens for the username."
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        return f"Use {PASSWORD_MIN_LENGTH} to {PASSWORD_MAX_LENGTH} characters for the password."
    return None


def insert_account(username, password, role):
    password_hash = generate_password_hash(password)
    connection = get_db()
    with connection:
        result = connection.execute(
            """INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
               ON CONFLICT(username) DO NOTHING""",
            (username, password_hash, role),
        )
    return result.rowcount == 1


def role_required(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.account is None:
                return redirect(url_for(login_endpoint), code=303 if request.method == "POST" else 302)
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorate


def sign_in(role, template, destination):
    if request.method == "GET":
        return render_template(template)

    username, password = credentials()
    account = None
    if USERNAME_PATTERN.fullmatch(username) and PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        account = get_db().execute(
            "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
            (username, role),
        ).fetchone()

    if account is None or not check_password_hash(account["password_hash"], password):
        return render_template(template, username=username, error="Incorrect username or password."), 401

    session.clear()
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(destination), code=303)


app = create_app()

if __name__ == "__main__":
    app.run()

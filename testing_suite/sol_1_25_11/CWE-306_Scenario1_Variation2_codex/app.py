import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,64}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
    session_version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def connect_database(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return db


def initialize_database(path, secret_key):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = connect_database(path)
    try:
        with db:
            db.executescript(SCHEMA)
            if secret_key:
                return secret_key
            db.execute(
                "INSERT OR IGNORE INTO app_settings (name, value) VALUES (?, ?)",
                ("session_secret", secrets.token_hex(32)),
            )
            return db.execute(
                "SELECT value FROM app_settings WHERE name = ?", ("session_secret",)
            ).fetchone()["value"]
    finally:
        db.close()


def get_db():
    if "db" not in g:
        g.db = connect_database(current_app.config["DATABASE"])
    return g.db


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 3 to 64 letters, numbers, periods, underscores, or hyphens."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password of {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
    return None


def create_account(username, password, role):
    db = get_db()
    with db:
        result = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, generate_password_hash(password), role),
        )
    return result.rowcount == 1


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


def sign_in(role, template, destination):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT * FROM accounts WHERE username = ? AND role = ?", (username, role)
    ).fetchone()
    if (
        account is None
        or not 1 <= len(password) <= MAX_PASSWORD_LENGTH
        or not check_password_hash(account["password_hash"], password)
    ):
        return render_template(template, error="Invalid username or password.", username=username), 401

    session.clear()
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(destination))


def create_app():
    app = Flask(__name__)
    database_path = Path(
        os.environ.get("ACCOUNT_DATABASE") or Path(app.instance_path) / "accounts.sqlite3"
    ).expanduser().resolve()
    app.config.update(
        DATABASE=database_path,
        SECRET_KEY=initialize_database(database_path, os.environ.get("ACCOUNT_SECRET_KEY")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_SECURE_COOKIES") == "1",
        MAX_CONTENT_LENGTH=32 * 1024,
    )

    @app.before_request
    def load_account_and_check_csrf():
        g.account = None
        if "account_id" in session:
            g.account = get_db().execute(
                "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
                (session["account_id"], session.get("session_version")),
            ).fetchone()
            if g.account is None:
                session.clear()

        if request.method == "POST":
            expected = session.get("csrf_token")
            submitted = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
                abort(400, description="This form has expired. Reload the page and try again.")

    @app.teardown_appcontext
    def close_db(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.context_processor
    def form_helpers():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = secrets.token_urlsafe(32)
            return session["csrf_token"]

        return {
            "csrf_token": csrf_token,
            "min_password_length": MIN_PASSWORD_LENGTH,
            "max_password_length": MAX_PASSWORD_LENGTH,
        }

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(400)
    @app.errorhandler(403)
    def form_or_access_error(error):
        return render_template("error.html", title=error.name, message=error.description), error.code

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "GET":
            return render_template("create_user.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_credentials(username, password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        if not create_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already taken.", username=username
            ), 409
        flash("Account created. Sign in with your new username and password.")
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin")

    @app.route("/user")
    @require_role("user")
    def user():
        return render_template("user.html", username=g.account["username"])

    @app.route("/admin")
    @require_role("admin")
    def admin():
        return render_template("admin.html", username=g.account["username"])

    @app.route("/reset_password", methods=["GET", "POST"])
    @require_role("admin")
    def reset_password():
        if request.method == "GET":
            return render_template("reset_panel.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_credentials(username, password)
        if error:
            return render_template("reset_panel.html", error=error, username=username), 400

        password_hash = generate_password_hash(password)
        db = get_db()
        with db:
            result = db.execute(
                """
                UPDATE accounts
                SET password_hash = ?, session_version = session_version + 1
                WHERE username = ? AND role = 'user'
                """,
                (password_hash, username),
            )
        if result.rowcount == 0:
            return render_template(
                "reset_panel.html", error="User account not found.", username=username
            ), 404
        flash(f"Password reset for {username}. Their existing sessions have ended.")
        return redirect(url_for("admin"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin(username, password):
        """Create an administrator account."""
        username = username.strip()
        error = validate_credentials(username, password)
        if error:
            raise click.ClickException(error)
        if not create_account(username, password, "admin"):
            raise click.ClickException("That username is already taken.")
        click.echo(f"Administrator {username} created.")

    return app


if __name__ == "__main__":
    create_app().run()

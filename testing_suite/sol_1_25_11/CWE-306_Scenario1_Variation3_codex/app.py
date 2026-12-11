import os
import re
import secrets
import sqlite3
from contextlib import closing
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request,
    session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


def connect_database(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(path, secret_key):
    with closing(connect_database(path)) as database, database:
        database.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                session_version INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS settings (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        if secret_key:
            return secret_key

        database.execute(
            "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
            ("secret_key", secrets.token_hex(32)),
        )
        return database.execute(
            "SELECT value FROM settings WHERE name = ?", ("secret_key",)
        ).fetchone()["value"]


def get_database():
    if "database" not in g:
        g.database = connect_database(current_app.config["DATABASE"])
    return g.database


def close_database(_error):
    database = g.pop("database", None)
    if database is not None:
        database.close()


def username_error(username):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username):
        return "Enter a username of 1 to 64 letters, numbers, dots, underscores, or hyphens."
    return None


def password_error(password):
    if not 8 <= len(password) <= 128:
        return "Enter a password between 8 and 128 characters."
    return None


def add_account(username, password, role):
    database = get_database()
    password_hash = generate_password_hash(password)
    with database:
        result = database.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    return result.rowcount == 1


def load_account():
    g.account = None
    if "account_id" in session:
        g.account = get_database().execute(
            """
            SELECT id, username, role FROM accounts
            WHERE id = ? AND session_version = ?
            """,
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def check_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "").encode("utf-8")
        if not expected or not secrets.compare_digest(expected.encode("utf-8"), submitted):
            abort(400, description="This form has expired. Reopen the page and try again.")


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


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("ACCOUNT_DATABASE") or Path(app.instance_path) / "accounts.sqlite3",
        SECRET_KEY=os.environ.get("ACCOUNT_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_HTTPS") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    app.config.update(config or {})
    database_path = Path(app.config["DATABASE"]).expanduser().resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    app.config["DATABASE"] = database_path
    app.secret_key = initialize_database(database_path, app.secret_key)
    app.config["DUMMY_PASSWORD_HASH"] = generate_password_hash(secrets.token_hex(32))

    app.teardown_appcontext(close_database)
    app.before_request(load_account)
    app.before_request(check_csrf)
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.cache_control.no_store = True
        return response

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(413)
    def show_error(error):
        return render_template(
            "error.html", title=error.name, description=error.description
        ), error.code

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "GET":
            return render_template("create_user.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = username_error(username) or password_error(password)
        if error:
            return render_template("create_user.html", username=username, error=error), 400
        if not add_account(username, password, "user"):
            return render_template(
                "create_user.html", username=username, error="That username is already in use."
            ), 409

        flash("Your account is ready. Sign in to continue.", "success")
        return redirect(url_for("login"), code=303)

    def sign_in(role):
        template = "admin_login.html" if role == "admin" else "login.html"
        if request.method == "GET":
            if g.account is not None and g.account["role"] == role:
                return redirect(url_for(role))
            return render_template(template)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = None
        if not username_error(username) and 1 <= len(password) <= 128:
            account = get_database().execute(
                "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
                (username, role),
            ).fetchone()
            password_hash = account["password_hash"] if account else app.config["DUMMY_PASSWORD_HASH"]
            if check_password_hash(password_hash, password) and account is not None:
                session.clear()
                session["account_id"] = account["id"]
                session["session_version"] = account["session_version"]
                return redirect(url_for(role), code=303)

        return render_template(
            template, username=username, error="Incorrect username or password."
        ), 401

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin")

    @app.route("/user")
    @require_role("user")
    def user():
        return render_template("user.html")

    @app.route("/admin")
    @require_role("admin")
    def admin():
        return render_template("admin.html")

    @app.route("/reset_password", methods=["GET", "POST"])
    @require_role("admin")
    def reset_password():
        if request.method == "GET":
            return render_template("reset_panel.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = username_error(username) or password_error(password)
        if error:
            return render_template("reset_panel.html", username=username, error=error), 400

        database = get_database()
        password_hash = generate_password_hash(password)
        with database:
            result = database.execute(
                """
                UPDATE accounts SET password_hash = ?, session_version = session_version + 1
                WHERE username = ? AND role = 'user'
                """,
                (password_hash, username),
            )
        if result.rowcount == 0:
            return render_template(
                "reset_panel.html", username=username, error="No user account matches that username."
            ), 404

        flash(f"Password reset for {username}.", "success")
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
        error = username_error(username) or password_error(password)
        if error:
            raise click.ClickException(error)
        if not add_account(username, password, "admin"):
            raise click.ClickException("That username is already in use.")
        click.echo(f"Created admin account {username}.")

    return app


app = create_app()


if __name__ == "__main__":
    app.run()

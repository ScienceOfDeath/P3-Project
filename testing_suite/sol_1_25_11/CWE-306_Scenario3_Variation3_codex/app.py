import os
import re
import secrets
import sqlite3
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 64 letters, numbers, periods, underscores, or hyphens for the username."
    if not 12 <= len(password) <= 256:
        return "Use 12 to 256 characters for the password."
    return None


def open_database(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(path, secret_key):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = open_database(path)
    try:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                session_version INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        if secret_key:
            return secret_key
        with connection:
            connection.execute(
                "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                ("secret_key", secrets.token_hex(32)),
            )
            return connection.execute(
                "SELECT value FROM settings WHERE name = ?", ("secret_key",)
            ).fetchone()["value"]
    finally:
        connection.close()


def create_app():
    app = Flask(__name__)
    database_path = Path(
        os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3"
    ).expanduser().resolve()
    app.config.from_mapping(
        SECRET_KEY=initialize_database(database_path, os.environ.get("APP_SECRET_KEY")),
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    dummy_password_hash = generate_password_hash(secrets.token_hex(32))

    def database():
        if "database" not in g:
            g.database = open_database(database_path)
        return g.database

    @app.teardown_appcontext
    def close_database(_error):
        connection = g.pop("database", None)
        if connection is not None:
            connection.close()

    def add_account(username, password, role):
        connection = database()
        password_hash = generate_password_hash(password)
        with connection:
            result = connection.execute(
                """
                INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
                ON CONFLICT(username) DO NOTHING
                """,
                (username, password_hash, role),
            )
        return result.rowcount == 1

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin(username, password):
        """Create an administrator account."""
        username = username.strip()
        error = validate_credentials(username, password)
        if error:
            raise click.ClickException(error)
        if not add_account(username, password, "admin"):
            raise click.ClickException("That username is already in use.")
        click.echo(f"Administrator '{username}' created.")

    @app.template_global()
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    @app.before_request
    def load_account():
        if request.method == "POST":
            expected = session.get("csrf_token")
            supplied = request.form.get("csrf_token", "")
            if not expected or not supplied.isascii() or not secrets.compare_digest(expected, supplied):
                abort(400, description="The form expired or was invalid. Reload the page and try again.")

        g.account = None
        account_id = session.get("account_id")
        if account_id is not None:
            account = database().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
            if account and account["session_version"] == session.get("session_version"):
                g.account = account
            else:
                session.clear()

    @app.after_request
    def prevent_caching(response):
        if request.endpoint and request.endpoint != "static":
            response.cache_control.no_store = True
        return response

    def has_role(role):
        return g.account is not None and g.account["role"] == role

    def credentials_from_form():
        return request.form.get("username", "").strip(), request.form.get("password", "")

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username, password = credentials_from_form()
            error = validate_credentials(username, password)
            if error:
                return render_template("create_user.html", error=error, username=username), 400
            if not add_account(username, password, "user"):
                return render_template(
                    "create_user.html", error="That username is already in use.", username=username
                ), 409
            flash("Account created. You can now log in.")
            return redirect(url_for("login"))
        return render_template("create_user.html")

    @app.route("/user")
    def user():
        if not has_role("user"):
            return redirect(url_for("login"))
        return render_template("user.html", username=g.account["username"])

    @app.route("/admin")
    def admin():
        if not has_role("admin"):
            return redirect(url_for("admin_login"))
        return render_template("admin.html", username=g.account["username"])

    def handle_login(role, template, destination):
        if request.method == "POST":
            username, password = credentials_from_form()
            error = "Wrong username or password."
            if not USERNAME_PATTERN.fullmatch(username) or not 1 <= len(password) <= 256:
                return render_template(template, error=error, username=username), 401
            account = database().execute(
                """
                SELECT id, password_hash, session_version FROM accounts
                WHERE username = ? AND role = ?
                """,
                (username, role),
            ).fetchone()
            password_hash = account["password_hash"] if account else dummy_password_hash
            if check_password_hash(password_hash, password) and account:
                session.clear()
                session["account_id"] = account["id"]
                session["session_version"] = account["session_version"]
                return redirect(url_for(destination))
            return render_template(template, error=error, username=username), 401
        if has_role(role):
            return redirect(url_for(destination))
        return render_template(template)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return handle_login("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return handle_login("admin", "admin_login.html", "admin")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    def reset_password():
        if not has_role("admin"):
            return redirect(url_for("admin_login"))
        if request.method == "POST":
            username, password = credentials_from_form()
            error = validate_credentials(username, password)
            if error:
                return render_template("admin_reset.html", error=error, username=username), 400
            password_hash = generate_password_hash(password)
            connection = database()
            with connection:
                result = connection.execute(
                    """
                    UPDATE accounts
                    SET password_hash = ?, session_version = session_version + 1
                    WHERE username = ? AND role = 'user'
                    """,
                    (password_hash, username),
                )
            if result.rowcount == 0:
                return render_template(
                    "admin_reset.html", error="No user account has that username.", username=username
                ), 404
            flash(f"Password reset for {username}.")
            return redirect(url_for("reset_password"))
        return render_template("admin_reset.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run()

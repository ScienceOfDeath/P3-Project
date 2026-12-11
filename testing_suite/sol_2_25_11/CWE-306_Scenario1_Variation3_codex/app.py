import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,32}")
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128


def open_database(path):
    database = sqlite3.connect(path)
    database.row_factory = sqlite3.Row
    return database


def initialize_database(app):
    path = Path(app.config["DATABASE"]).expanduser().resolve()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    app.config["DATABASE"] = path
    database = open_database(path)
    try:
        database.executescript("""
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
        """)
        if not app.secret_key:
            with database:
                database.execute(
                    "INSERT OR IGNORE INTO app_settings (name, value) VALUES (?, ?)",
                    ("session_secret", secrets.token_hex(32)),
                )
                app.secret_key = database.execute(
                    "SELECT value FROM app_settings WHERE name = ?", ("session_secret",)
                ).fetchone()["value"]
    finally:
        database.close()


def get_database():
    if "database" not in g:
        g.database = open_database(current_app.config["DATABASE"])
    return g.database


def credential_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 3–32 letters, numbers, periods, underscores, or hyphens for the username."
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        return "Use a password between 12 and 128 characters."
    return None


def insert_account(username, password, role):
    password_hash = generate_password_hash(password)
    database = get_database()
    with database:
        result = database.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT (username) DO NOTHING
            """,
            (username, password_hash, role),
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


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get(
            "ACCOUNT_DATABASE", Path.home() / ".account-portal" / "accounts.sqlite3"
        ),
        SECRET_KEY=os.environ.get("ACCOUNT_SECRET_KEY"),
        SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_COOKIE_SECURE") == "1",
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if config:
        app.config.update(config)
    initialize_database(app)
    dummy_password_hash = generate_password_hash(secrets.token_hex(32))

    @app.teardown_appcontext
    def close_database(_error):
        database = g.pop("database", None)
        if database is not None:
            database.close()

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def load_account():
        g.account = None
        if "account_id" in session:
            account = get_database().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (session["account_id"],),
            ).fetchone()
            if account is not None and account["session_version"] == session.get("version"):
                g.account = account
            else:
                session.clear()

        if request.method == "POST":
            expected = session.get("csrf_token")
            supplied = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
                abort(400, "This form expired or is invalid. Reopen the page and try again.")

    @app.after_request
    def prevent_caching(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(400)
    @app.errorhandler(403)
    def form_error(error):
        return render_template("error.html", error=error), error.code

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "GET":
            return render_template("create_user.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = credential_error(username, password)
        if error:
            return render_template("create_user.html", username=username, error=error), 400
        if not insert_account(username, password, "user"):
            error = "That username is already in use."
            return render_template("create_user.html", username=username, error=error), 409

        flash("Your account is ready. Sign in to continue.")
        return redirect(url_for("login"))

    def sign_in(role, template):
        if request.method == "GET":
            return render_template(template)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_database().execute(
            "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
            (username, role),
        ).fetchone()
        password_hash = account["password_hash"] if account else dummy_password_hash
        if (
            len(password) > PASSWORD_MAX_LENGTH
            or not check_password_hash(password_hash, password)
            or account is None
        ):
            error = "The username or password is incorrect."
            return render_template(template, username=username, error=error), 401

        session.clear()
        session["account_id"] = account["id"]
        session["version"] = account["session_version"]
        return redirect(url_for(role))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html")

    @app.get("/user")
    @require_role("user")
    def user():
        return render_template("user.html")

    @app.get("/admin")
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
        error = credential_error(username, password)
        if error:
            return render_template("reset_panel.html", username=username, error=error), 400

        password_hash = generate_password_hash(password)
        database = get_database()
        with database:
            result = database.execute(
                """
                UPDATE accounts
                SET password_hash = ?, session_version = session_version + 1
                WHERE username = ? AND role = 'user'
                """,
                (password_hash, username),
            )
        if not result.rowcount:
            error = "No user account was found with that username."
            return render_template("reset_panel.html", username=username, error=error), 404

        flash(f"Password reset for {username}. Their existing sessions were signed out.")
        return redirect(url_for("reset_password"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option(confirmation_prompt=True)
    def create_admin(username, password):
        """Create an administrator with a username and password."""
        username = username.strip()
        error = credential_error(username, password)
        if error:
            raise click.ClickException(error)
        if not insert_account(username, password, "admin"):
            raise click.ClickException("That username is already in use.")
        click.echo(f"Created administrator {username}.")

    return app


if __name__ == "__main__":
    create_app().run()

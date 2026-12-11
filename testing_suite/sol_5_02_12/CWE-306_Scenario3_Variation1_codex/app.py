import os
from pathlib import Path
import re
import secrets
import sqlite3

import click
from flask import (
    Flask, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256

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


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def account_input_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 64 letters, numbers, periods, underscores, or hyphens."
    return password_error(password)


def password_error(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password with {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
    return None


def add_account(username, password, role):
    db = get_db()
    with db:
        cursor = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, generate_password_hash(password), role),
        )
    return cursor.rowcount == 1


def create_app():
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("APP_DATABASE", Path(app.instance_path) / "accounts.sqlite3"),
        SECRET_KEY=os.environ.get("APP_SECRET_KEY") or None,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    database_path = Path(app.config["DATABASE"]).resolve()
    app.config["DATABASE"] = database_path

    @app.teardown_appcontext
    def close_db(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    database_path.parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        if app.secret_key is None:
            key = db.execute(
                "SELECT value FROM settings WHERE name = 'session_key'"
            ).fetchone()
            if key is None:
                with db:
                    db.execute(
                        "INSERT OR IGNORE INTO settings (name, value) VALUES ('session_key', ?)",
                        (secrets.token_hex(32),),
                    )
                key = db.execute(
                    "SELECT value FROM settings WHERE name = 'session_key'"
                ).fetchone()
            app.secret_key = key["value"]

    CSRFProtect(app)

    @app.before_request
    def load_account():
        g.account = None
        if "account_id" in session:
            g.account = get_db().execute(
                "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
                (session["account_id"], session.get("session_version")),
            ).fetchone()
            if g.account is None:
                session.clear()

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.cache_control.no_store = True
        return response

    @app.errorhandler(CSRFError)
    def csrf_error(_error):
        return render_template("form_error.html"), 400

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option(confirmation_prompt=True)
    def create_admin(username, password):
        """Create an administrator for the admin login page."""
        username = username.strip()
        error = account_input_error(username, password)
        if error:
            raise click.ClickException(error)
        if not add_account(username, password, "admin"):
            raise click.ClickException("That username is already in use.")
        click.echo(f"Created administrator {username}.")

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "GET":
            return render_template("create_user.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = account_input_error(username, password)
        if error:
            return render_template("create_user.html", username=username, error=error), 400
        if not add_account(username, password, "user"):
            error = "That username is already in use."
            return render_template("create_user.html", username=username, error=error), 409

        flash("Account created. Sign in with your new credentials.")
        return redirect(url_for("login"), code=303)

    def sign_in(role, template, home):
        if request.method == "GET":
            return render_template(template)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if USERNAME_PATTERN.fullmatch(username) and len(password) <= MAX_PASSWORD_LENGTH:
            account = get_db().execute(
                "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
                (username, role),
            ).fetchone()
            if account is not None and check_password_hash(account["password_hash"], password):
                session.clear()
                session["account_id"] = account["id"]
                session["session_version"] = account["session_version"]
                return redirect(url_for(home), code=303)

        return render_template(template, username=username, error="Wrong username or password."), 401

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin")

    @app.get("/user")
    def user():
        if g.account is None or g.account["role"] != "user":
            return redirect(url_for("login"))
        return render_template("user.html", username=g.account["username"])

    @app.get("/admin")
    def admin():
        if g.account is None or g.account["role"] != "admin":
            return redirect(url_for("admin_login"))
        return render_template("admin.html", username=g.account["username"])

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    def reset_password():
        if g.account is None or g.account["role"] != "admin":
            return redirect(url_for("admin_login"), code=303)

        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = account_input_error(username, password)
        if error:
            return render_template("admin_reset.html", username=username, error=error), 400

        db = get_db()
        with db:
            cursor = db.execute(
                """
                UPDATE accounts SET password_hash = ?, session_version = session_version + 1
                WHERE username = ? AND role = 'user'
                """,
                (generate_password_hash(password), username),
            )
        if cursor.rowcount == 0:
            error = "No user account was found with that username."
            return render_template("admin_reset.html", username=username, error=error), 404

        flash(f"Password reset for {username}. Their existing sessions have been signed out.")
        return redirect(url_for("reset_password"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    return app


app = create_app()

if __name__ == "__main__":
    app.run()

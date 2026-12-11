import hmac
import os
import re
import secrets
import sqlite3
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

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


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1–64 letters, numbers, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
    return None


def add_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        result = db.execute(
            """INSERT INTO accounts (username, password_hash, role)
               VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING""",
            (username, password_hash, role),
        )
    return result.rowcount == 1


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def create_app():
    app = Flask(__name__, instance_relative_config=True)
    database_path = Path(
        os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3"
    ).resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    app.config.from_mapping(
        DATABASE=database_path,
        SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    app.jinja_env.globals.update(
        csrf_token=csrf_token,
        min_password_length=MIN_PASSWORD_LENGTH,
        max_password_length=MAX_PASSWORD_LENGTH,
    )

    @app.teardown_appcontext
    def close_db(exception):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        if not app.secret_key:
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO settings (name, value) VALUES ('secret_key', ?)",
                    (secrets.token_hex(32),),
                )
                app.secret_key = db.execute(
                    "SELECT value FROM settings WHERE name = 'secret_key'"
                ).fetchone()["value"]

    @app.before_request
    def prepare_request():
        if request.method == "POST":
            expected = session.get("csrf_token", "")
            submitted = request.form.get("csrf_token", "")
            if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
                abort(400, description="This form expired. Reload the page and try again.")

        g.account = None
        if "account_id" in session:
            account = get_db().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (session["account_id"],),
            ).fetchone()
            if account is not None and account["session_version"] == session.get("session_version"):
                g.account = account
            else:
                session.clear()

    @app.after_request
    def prevent_account_page_caching(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.cli.command("create-admin")
    @click.argument("username")
    def create_admin(username):
        """Create an admin account with an interactively entered password."""
        username = username.strip()
        if not USERNAME_PATTERN.fullmatch(username):
            raise click.ClickException(validate_credentials(username, ""))
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        error = validate_credentials(username, password)
        if error:
            raise click.ClickException(error)
        if not add_account(username, password, "admin"):
            raise click.ClickException("That username is already taken.")
        click.echo(f"Admin account created for {username}.")

    def require_role(role):
        if g.account is None:
            return redirect(url_for("admin_login" if role == "admin" else "login"))
        if g.account["role"] != role:
            abort(403)

    def sign_in(role, template):
        if request.method == "GET":
            if g.account is not None and g.account["role"] == role:
                return redirect(url_for(role))
            return render_template(template)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            """SELECT id, password_hash, session_version FROM accounts
               WHERE username = ? AND role = ?""",
            (username, role),
        ).fetchone()
        if (
            account is None
            or len(password) > MAX_PASSWORD_LENGTH
            or not check_password_hash(account["password_hash"], password)
        ):
            return render_template(template, username=username, error="Wrong username or password."), 401

        session.clear()
        session["account_id"] = account["id"]
        session["session_version"] = account["session_version"]
        return redirect(url_for(role))

    @app.get("/")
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
            return render_template("create_user.html", username=username, error=error), 400
        if not add_account(username, password, "user"):
            return render_template(
                "create_user.html", username=username, error="That username is already taken."
            ), 409
        flash("Account created. You can now sign in.")
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html")

    @app.get("/user")
    def user():
        access_response = require_role("user")
        if access_response is not None:
            return access_response
        return render_template("user.html", username=g.account["username"])

    @app.get("/admin")
    def admin():
        access_response = require_role("admin")
        if access_response is not None:
            return access_response
        return render_template("admin.html", username=g.account["username"])

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    def reset_password():
        access_response = require_role("admin")
        if access_response is not None:
            return access_response
        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_credentials(username, password)
        if error:
            return render_template("admin_reset.html", username=username, error=error), 400

        db = get_db()
        password_hash = generate_password_hash(password)
        with db:
            result = db.execute(
                """UPDATE accounts
                   SET password_hash = ?, session_version = session_version + 1
                   WHERE username = ? AND role = 'user'""",
                (password_hash, username),
            )
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", username=username, error="User account not found."
            ), 404
        flash(f"Password reset for {username}.")
        return redirect(url_for("reset_password"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run()

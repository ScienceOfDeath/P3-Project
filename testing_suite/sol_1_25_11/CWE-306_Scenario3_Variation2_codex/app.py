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
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def password_error(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters."


def create_account(username, password, role):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 64 letters, numbers, periods, underscores, or hyphens."
    error = password_error(password)
    if error:
        return error

    db = get_db()
    with db:
        result = db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT(username) DO NOTHING",
            (username, generate_password_hash(password), role),
        )
    if result.rowcount == 0:
        return "That username is already taken."


def require_role(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                login_page = "admin_login" if role == "admin" else "login"
                return redirect(url_for(login_page), code=303)
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return protected_view

    return decorate


def sign_in(role, template, destination, fallback_hash):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if USERNAME_PATTERN.fullmatch(username) and 0 < len(password) <= MAX_PASSWORD_LENGTH:
        account = get_db().execute(
            "SELECT id, password_hash, session_version FROM accounts "
            "WHERE username = ? AND role = ?",
            (username, role),
        ).fetchone()
        password_hash = account["password_hash"] if account else fallback_hash
        if check_password_hash(password_hash, password) and account:
            session.clear()
            session.permanent = True
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(destination), code=303)

    return render_template(
        template, username=username, error="Invalid username or password."
    ), 401


def create_app():
    app = Flask(__name__)
    app.config.update(
        MAX_CONTENT_LENGTH=16 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_PORTAL_SECURE_COOKIE") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_REFRESH_EACH_REQUEST=False,
    )
    database_path = Path(
        os.environ.get("ACCOUNT_PORTAL_DATABASE")
        or Path(app.instance_path) / "accounts.sqlite3"
    ).expanduser().resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    app.config["DATABASE"] = database_path

    @app.teardown_appcontext
    def close_db(error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.context_processor
    def form_context():
        return {
            "csrf_token": csrf_token,
            "min_password_length": MIN_PASSWORD_LENGTH,
            "max_password_length": MAX_PASSWORD_LENGTH,
        }

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    @app.before_request
    def load_account():
        g.account = None
        if "account_id" in session:
            g.account = get_db().execute(
                "SELECT id, username, role FROM accounts "
                "WHERE id = ? AND session_version = ?",
                (session["account_id"], session.get("session_version")),
            ).fetchone()
            if g.account is None:
                session.clear()

        if request.method == "POST" and request.endpoint:
            expected = session.get("csrf_token")
            supplied = request.form.get("csrf_token", "")
            if not expected or not supplied.isascii() or not secrets.compare_digest(expected, supplied):
                abort(400, "This form has expired. Reload the page and try again.")

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(400)
    @app.errorhandler(403)
    def show_error(error):
        return render_template("error.html", error=error), error.code

    with app.app_context():
        db = get_db()
        db.executescript("""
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
        """)
        with db:
            db.execute(
                "INSERT INTO settings (name, value) VALUES ('secret_key', ?) "
                "ON CONFLICT(name) DO NOTHING",
                (secrets.token_hex(32),),
            )
            app.secret_key = db.execute(
                "SELECT value FROM settings WHERE name = 'secret_key'"
            ).fetchone()["value"]

    fallback_hash = generate_password_hash(secrets.token_urlsafe(32))

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin(username, password):
        """Create an administrator account."""
        username = username.strip()
        error = create_account(username, password, "admin")
        if error:
            raise click.ClickException(error)
        click.echo(f"Created administrator {username}.")

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            error = create_account(username, request.form.get("password", ""), "user")
            if error:
                return render_template("create_user.html", username=username, error=error), 400
            flash("Account created. Sign in with your username and password.")
            return redirect(url_for("login"), code=303)
        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user", fallback_hash)

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin", fallback_hash)

    @app.get("/user")
    @require_role("user")
    def user():
        return render_template("user.html")

    @app.get("/admin")
    @require_role("admin")
    def admin():
        return render_template("admin.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @require_role("admin")
    def reset_password():
        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = password_error(password)
        if error:
            return render_template("admin_reset.html", username=username, error=error), 400

        db = get_db()
        with db:
            result = db.execute(
                "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 "
                "WHERE username = ? AND role = 'user'",
                (generate_password_hash(password), username),
            )
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", username=username, error="User account not found."
            ), 404

        flash(f"Password reset for {username}. Their previous sessions have been signed out.")
        return redirect(url_for("reset_password"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    return app


if __name__ == "__main__":
    create_app().run()

import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,32}")
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.environ.get("APP_DATABASE", Path(app.instance_path) / "accounts.sqlite3"),
        SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    database = Path(app.config["DATABASE"]).resolve()
    database.parent.mkdir(parents=True, exist_ok=True)

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(database)
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        db = get_db()
        with db:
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
            if not app.secret_key:
                db.execute(
                    "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                    ("session_key", secrets.token_hex(32)),
                )
                app.secret_key = db.execute(
                    "SELECT value FROM settings WHERE name = ?", ("session_key",)
                ).fetchone()["value"]

    dummy_password_hash = generate_password_hash(secrets.token_hex(32))

    def create_account(username, password, role):
        db = get_db()
        password_hash = generate_password_hash(password)
        with db:
            result = db.execute(
                """
                INSERT INTO accounts (username, password_hash, role)
                VALUES (?, ?, ?)
                ON CONFLICT(username) DO NOTHING
                """,
                (username, password_hash, role),
            )
        return result.rowcount == 1

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    app.jinja_env.globals.update(
        csrf_token=csrf_token,
        min_password_length=MIN_PASSWORD_LENGTH,
        max_password_length=MAX_PASSWORD_LENGTH,
    )

    @app.before_request
    def check_session():
        if request.method == "POST":
            expected = session.get("csrf_token")
            supplied = request.form.get("csrf_token", "")
            if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
                abort(400, description="This form expired or is invalid. Reload it and try again.")

        g.account = None
        if "account_id" in session:
            account = get_db().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (session["account_id"],),
            ).fetchone()
            if account and account["session_version"] == session.get("session_version"):
                g.account = account
            else:
                session.clear()

    @app.after_request
    def set_response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        return response

    def require_role(role):
        if g.account is None:
            return redirect(url_for("admin_login" if role == "admin" else "login"))
        if g.account["role"] != role:
            abort(403, description="Your account does not have access to this page.")
        return None

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "GET":
            return render_template("create_user.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_account_form(username, password)
        if error:
            return render_template("create_user.html", username=username, error=error), 400
        if not create_account(username, password, "user"):
            return render_template(
                "create_user.html", username=username, error="That username is already taken."
            ), 409

        flash("Your account is ready. Sign in with your new password.")
        return redirect(url_for("login"), code=303)

    def sign_in(role, template, destination):
        if request.method == "GET":
            return render_template(template)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            """
            SELECT id, password_hash, session_version
            FROM accounts WHERE username = ? AND role = ?
            """,
            (username, role),
        ).fetchone()
        password_hash = account["password_hash"] if account else dummy_password_hash
        password_valid = len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(
            password_hash, password
        )
        if account and password_valid:
            session.clear()
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(destination), code=303)
        return render_template(template, username=username, error="Incorrect username or password."), 401

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin")

    @app.route("/user")
    def user():
        denied = require_role("user")
        if denied is not None:
            return denied
        return render_template("user.html", username=g.account["username"])

    @app.route("/admin")
    def admin():
        denied = require_role("admin")
        if denied is not None:
            return denied
        return render_template("admin.html", username=g.account["username"])

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    def reset_password():
        denied = require_role("admin")
        if denied is not None:
            return denied
        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_account_form(username, password)
        if error:
            return render_template("admin_reset.html", username=username, error=error), 400

        db = get_db()
        password_hash = generate_password_hash(password)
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
                "admin_reset.html", username=username, error="No user account has that username."
            ), 404

        flash(f"Password reset for {username}. Their existing sessions have been signed out.")
        return redirect(url_for("admin"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(405)
    @app.errorhandler(413)
    def show_error(error):
        return render_template("error.html", error=error), error.code

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin(username, password):
        """Create an administrator account with an interactive password prompt."""
        username = username.strip()
        error = validate_credentials(username, password)
        if error:
            raise click.ClickException(error)
        if not create_account(username, password, "admin"):
            raise click.ClickException("That username is already taken.")
        click.echo(f"Administrator {username} created.")

    return app


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Enter 3 to 32 letters (A–Z), numbers, dots, hyphens, or underscores for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Enter a password with {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
    return None


def validate_account_form(username, password):
    error = validate_credentials(username, password)
    if error:
        return error
    if password != request.form.get("password_confirmation"):
        return "The passwords do not match."
    return None


app = create_app()

if __name__ == "__main__":
    app.run()

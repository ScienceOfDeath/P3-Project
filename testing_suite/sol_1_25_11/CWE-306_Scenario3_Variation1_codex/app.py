import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import click
from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[a-zA-Z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


def create_app():
    app = Flask(__name__)
    database = Path(
        os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3"
    ).resolve()
    database.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(database)) as db, db:
        db.executescript("""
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
        db.execute(
            "INSERT OR IGNORE INTO app_settings (name, value) VALUES (?, ?)",
            ("session_secret", secrets.token_hex(32)),
        )
        session_secret = db.execute(
            "SELECT value FROM app_settings WHERE name = ?", ("session_secret",)
        ).fetchone()[0]

    app.config.update(
        DATABASE=database,
        SECRET_KEY=os.environ.get("APP_SECRET_KEY") or session_secret,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    CSRFProtect(app)
    app.jinja_env.globals.update(
        min_password_length=MIN_PASSWORD_LENGTH,
        max_password_length=MAX_PASSWORD_LENGTH,
    )
    fallback_hash = generate_password_hash(secrets.token_hex(32))

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def add_account(username, password, role):
        db = get_db()
        with db:
            result = db.execute(
                """INSERT INTO accounts (username, password_hash, role)
                   VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING""",
                (username, generate_password_hash(password), role),
            )
        return result.rowcount == 1

    @app.before_request
    def load_account():
        g.account = None
        account_id = session.get("account_id")
        if account_id is None:
            return
        account = get_db().execute(
            "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
            (account_id,),
        ).fetchone()
        if account is None or account["session_version"] != session.get("session_version"):
            session.clear()
            return
        g.account = account

    @app.errorhandler(CSRFError)
    def invalid_form(error):
        return render_template(
            "form_error.html",
            message="This form expired or could not be verified. Open it again and retry.",
        ), 400

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.cache_control.no_store = True
        return response

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method != "POST":
            return render_template("create_user.html")
        username, password = form_credentials()
        error = validate_credentials(username, password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        if not add_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already in use.", username=username
            ), 409
        flash("Account created. You can now sign in.")
        return redirect(url_for("login"))

    def sign_in(role, template):
        if request.method != "POST":
            return render_template(template)
        username, password = form_credentials()
        if USERNAME_PATTERN.fullmatch(username) and 0 < len(password) <= MAX_PASSWORD_LENGTH:
            account = get_db().execute(
                "SELECT * FROM accounts WHERE username = ? AND role = ?", (username, role)
            ).fetchone()
            password_hash = account["password_hash"] if account else fallback_hash
            if check_password_hash(password_hash, password) and account is not None:
                session.clear()
                session.permanent = True
                session["account_id"] = account["id"]
                session["session_version"] = account["session_version"]
                return redirect(url_for(role))
        return render_template(template, error="Wrong username or password.", username=username), 401

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html")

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
            return redirect(url_for("admin_login"))
        if request.method != "POST":
            return render_template("admin_reset.html")
        username, password = form_credentials()
        error = validate_credentials(username, password)
        if error:
            return render_template("admin_reset.html", error=error, username=username), 400
        db = get_db()
        with db:
            result = db.execute(
                """UPDATE accounts
                   SET password_hash = ?, session_version = session_version + 1
                   WHERE username = ? AND role = 'user'""",
                (generate_password_hash(password), username),
            )
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", error="No user account has that username.", username=username
            ), 404
        flash(f"Password reset for {username}.")
        return redirect(url_for("reset_password"))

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
        if not add_account(username, password, "admin"):
            raise click.ClickException("That username is already in use.")
        click.echo(f"Created administrator {username}.")

    return app


def form_credentials():
    return request.form.get("username", "").strip(), request.form.get("password", "")


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Enter a username of 1 to 64 letters, digits, periods, hyphens, or underscores."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Enter a password of {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
    return None


app = create_app()

if __name__ == "__main__":
    app.run()

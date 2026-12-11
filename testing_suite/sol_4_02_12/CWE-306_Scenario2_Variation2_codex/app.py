import re
import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request,
    session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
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
    if not current_app.secret_key:
        key = db.execute(
            "SELECT value FROM app_settings WHERE name = 'secret_key'"
        ).fetchone()
        if key is None:
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO app_settings (name, value) VALUES (?, ?)",
                    ("secret_key", secrets.token_hex(32)),
                )
                key = db.execute(
                    "SELECT value FROM app_settings WHERE name = 'secret_key'"
                ).fetchone()
        current_app.secret_key = key["value"]


def credential_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1–64 letters, numbers, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
    return None


def insert_account(username, password, role):
    db = get_db()
    with db:
        result = db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT(username) DO NOTHING",
            (username, generate_password_hash(password), role),
        )
    return result.rowcount == 1


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def sign_in(role, template):
    if request.method == "GET":
        if g.account is not None and g.account["role"] == role:
            return redirect(url_for(role))
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts "
        "WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    if (account is None or len(password) > MAX_PASSWORD_LENGTH
            or not check_password_hash(account["password_hash"], password)):
        return render_template(
            template, error="Wrong username or password.", username=username,
        ), 401

    session.clear()
    session.permanent = True
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(role))


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=str(Path(app.instance_path) / "accounts.sqlite3"),
        MAX_CONTENT_LENGTH=16 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_REFRESH_EACH_REQUEST=False,
    )
    app.config.from_prefixed_env()
    if config is not None:
        app.config.update(config)
    app.config["DATABASE"] = str(Path(app.config["DATABASE"]).resolve())
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    app.add_template_global(csrf_token)
    app.add_template_global(MIN_PASSWORD_LENGTH, "min_password_length")
    app.add_template_global(MAX_PASSWORD_LENGTH, "max_password_length")

    with app.app_context():
        init_db()

    @app.before_request
    def load_account():
        g.account = None
        account_id = session.get("account_id")
        if account_id is not None:
            g.account = get_db().execute(
                "SELECT username, role FROM accounts WHERE id = ? AND session_version = ?",
                (account_id, session.get("session_version")),
            ).fetchone()
            if g.account is None:
                session.clear()

    @app.before_request
    def validate_form_token():
        if request.method != "POST":
            return
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, description="This form expired. Reopen the page and submit it again.")

    @app.after_request
    def prevent_page_caching(response):
        if response.mimetype == "text/html":
            response.cache_control.no_store = True
        return response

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
            return render_template("create_user.html", error=error, username=username), 400
        if not insert_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already taken.", username=username,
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
        if g.account is None:
            return redirect(url_for("login"))
        if g.account["role"] != "user":
            abort(403)
        return render_template("user.html")

    @app.get("/admin")
    def admin():
        if g.account is None:
            return redirect(url_for("admin_login"))
        if g.account["role"] != "admin":
            abort(403)
        return render_template("admin.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    def reset_password():
        if g.account is None:
            return redirect(url_for("admin_login"))
        if g.account["role"] != "admin":
            abort(403)
        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = credential_error(username, password)
        if error:
            return render_template("admin_reset.html", error=error, username=username), 400

        db = get_db()
        with db:
            result = db.execute(
                "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 "
                "WHERE username = ? AND role = 'user'",
                (generate_password_hash(password), username),
            )
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", error="No user account has that username.", username=username,
            ), 404
        flash(f"Password reset for {username}. Their existing sessions have been signed out.")
        return redirect(url_for("reset_password"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.cli.command("create-admin")
    @click.argument("username")
    def create_admin(username):
        """Create an administrator account."""
        username = username.strip()
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        error = credential_error(username, password)
        if error:
            raise click.ClickException(error)
        if not insert_account(username, password, "admin"):
            raise click.ClickException("That username is already taken.")
        click.echo(f"Administrator account created for {username}.")

    return app


if __name__ == "__main__":
    create_app().run()

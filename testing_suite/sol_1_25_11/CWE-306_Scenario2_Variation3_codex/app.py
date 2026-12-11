import hmac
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
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = r"[A-Za-z0-9_.-]{3,32}"
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def initialize(app):
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)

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
        if not app.secret_key:
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                    ("session_key", secrets.token_hex(32)),
                )
                app.secret_key = db.execute(
                    "SELECT value FROM settings WHERE name = ?", ("session_key",)
                ).fetchone()["value"]


def credentials_error(username, password):
    if not re.fullmatch(USERNAME_PATTERN, username):
        return "Use 3–32 letters, digits, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password with {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters."
    return None


def add_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )


@click.command("create-admin")
@click.argument("username")
@with_appcontext
def create_admin(username):
    """Create an administrator account with a hidden password prompt."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = credentials_error(username, password)
    if error:
        raise click.ClickException(error)
    try:
        add_account(username, password, "admin")
    except sqlite3.IntegrityError as exc:
        raise click.ClickException("That username is already in use.") from exc
    click.echo(f"Created administrator {username}.")


def load_account():
    g.account = None
    if "account_id" not in session:
        return
    account = get_db().execute(
        "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
        (session["account_id"],),
    ).fetchone()
    if account is None or account["session_version"] != session.get("session_version"):
        session.clear()
        return
    g.account = account


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_csrf():
    if request.method == "POST":
        submitted = request.form.get("csrf_token", "").encode("utf-8")
        expected = session.get("csrf_token", "").encode("utf-8")
        if not expected or not hmac.compare_digest(submitted, expected):
            abort(400, description="This form expired or is invalid. Reload the page and try again.")


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.account is None:
                return redirect(url_for("admin_login" if role == "admin" else "login"))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def create_user():
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = credentials_error(username, password)
        if error:
            return render_template("create_user.html", username=username, error=error), 400
        try:
            add_account(username, password, "user")
        except sqlite3.IntegrityError:
            return render_template(
                "create_user.html", username=username, error="That username is already in use."
            ), 409
        flash("Account created. You can sign in now.")
        return redirect(url_for("login"))
    return render_template("create_user.html", username=username)


def sign_in(role):
    template = "admin_login.html" if role == "admin" else "login.html"
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, role, password_hash, session_version FROM accounts WHERE username = ?",
            (username,),
        ).fetchone()
        password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
        if (
            len(password) <= MAX_PASSWORD_LENGTH
            and check_password_hash(password_hash, password)
            and account is not None
            and account["role"] == role
        ):
            session.clear()
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(role))
        return render_template(
            template, username=username, error="Incorrect username or password."
        ), 401
    return render_template(template, username=username)


@role_required("admin")
def reset_password():
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = credentials_error(username, password)
        if error:
            return render_template("admin_reset.html", username=username, error=error), 400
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
                "admin_reset.html", username=username, error="No user account found with that username."
            ), 404
        flash(f"Password reset for {username}.")
        return redirect(url_for("reset_password"))
    return render_template("admin_reset.html", username=username)


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.environ.get("DATABASE_PATH") or str(Path(app.instance_path) / "accounts.sqlite3"),
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if test_config is not None:
        app.config.update(test_config)

    app.teardown_appcontext(close_db)
    initialize(app)
    app.cli.add_command(create_admin)
    app.before_request(load_account)
    app.before_request(check_csrf)
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin")

    @app.get("/user")
    @role_required("user")
    def user():
        return render_template("user.html")

    @app.get("/admin")
    @role_required("admin")
    def admin():
        return render_template("admin.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", message="You don’t have access to this page."), 403

    @app.errorhandler(400)
    def bad_request(error):
        return render_template("error.html", message=error.description), 400

    @app.after_request
    def prevent_caching(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    app.add_url_rule("/create_user", view_func=create_user, methods=["GET", "POST"])
    app.add_url_rule("/admin/reset_password", view_func=reset_password, methods=["GET", "POST"])
    return app


if __name__ == "__main__":
    create_app().run()


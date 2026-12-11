import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.update(
    DATABASE=Path(os.environ.get("APP_DATABASE", Path(app.instance_path) / "accounts.sqlite3")).resolve(),
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIE") == "1",
)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def initialize_database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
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
        with db:
            db.execute(
                "INSERT INTO app_settings VALUES ('session_key', ?) ON CONFLICT(name) DO NOTHING",
                (secrets.token_hex(32),),
            )
            return db.execute(
                "SELECT value FROM app_settings WHERE name = 'session_key'"
            ).fetchone()[0]
    finally:
        db.close()


app.secret_key = initialize_database(app.config["DATABASE"])
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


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
def load_account_and_check_csrf():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()

    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "").encode()
        if not expected or not secrets.compare_digest(expected.encode(), submitted):
            abort(400, description="This form has expired. Open the page again and retry.")


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", message=error.description), 400


@app.after_request
def prevent_page_caching(response):
    if request.endpoint != "static":
        response.cache_control.no_store = True
    return response


def require_role(role):
    def decorate(view):
        @wraps(view)
        def guarded_view(*args, **kwargs):
            if g.account is None or g.account["role"] != role:
                return redirect(url_for("admin_login" if role == "admin" else "login"))
            return view(*args, **kwargs)

        return guarded_view

    return decorate


def credentials_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1–64 letters, numbers, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
    return None


def insert_account(username, password, role):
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


@app.cli.command("create-admin")
@click.argument("username")
def create_admin(username):
    """Create an admin account and prompt for its password."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = credentials_error(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Created admin account {username}.")


@app.get("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "GET":
        return render_template("create_user.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = credentials_error(username, password)
    if error:
        return render_template("create_user.html", username=username, error=error), 400
    if not insert_account(username, password, "user"):
        return render_template(
            "create_user.html", username=username, error="That username is already taken."
        ), 409

    flash("Your account is ready. Sign in to continue.")
    return redirect(url_for("login"), code=303)


def sign_in(role, template):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
    if len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(password_hash, password) and account:
        session.clear()
        session["account_id"] = account["id"]
        session["session_version"] = account["session_version"]
        return redirect(url_for(role), code=303)

    return render_template(template, username=username, error="Invalid username or password."), 401


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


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
    error = credentials_error(username, password)
    if error:
        return render_template("reset_panel.html", username=username, error=error), 400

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
            "reset_panel.html", username=username, error="No user account has that username."
        ), 404

    flash(f"Password updated for {username}. Their existing sessions have been signed out.")
    return redirect(url_for("reset_password"), code=303)


if __name__ == "__main__":
    app.run()

import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

app = Flask(__name__, instance_path=os.environ.get("APP_INSTANCE_PATH"))
app.config.update(
    DATABASE=Path(app.instance_path) / "accounts.sqlite3",
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
)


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


def initialize_database():
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            username TEXT COLLATE NOCASE NOT NULL UNIQUE,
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


def credentials_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 64 letters, numbers, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters."
    return None


def add_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        cursor = db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT(username) DO NOTHING",
            (username, password_hash, role),
        )
    return cursor.rowcount == 1


@app.cli.command("create-admin")
@click.argument("username")
def create_admin(username):
    """Create an administrator account."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = credentials_error(username, password)
    if error:
        raise click.ClickException(error)
    if not add_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator {username} created.")


@app.before_request
def load_account():
    g.account = None
    account_id = session.get("account_id")
    if account_id is None:
        return
    g.account = get_db().execute(
        "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
        (account_id, session.get("session_version")),
    ).fetchone()
    if g.account is None:
        session.clear()


with app.app_context():
    initialize_database()

CSRFProtect(app)
app.jinja_env.globals.update(
    min_password_length=MIN_PASSWORD_LENGTH,
    max_password_length=MAX_PASSWORD_LENGTH,
)


@app.errorhandler(CSRFError)
def handle_csrf_error(_error):
    return render_template("form_expired.html"), 400


@app.after_request
def prevent_page_caching(response):
    if request.endpoint != "static":
        response.cache_control.no_store = True
    return response


def require_role(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None or g.account["role"] != role:
                return redirect(url_for(login_endpoint))
            return view(*args, **kwargs)

        return protected_view

    return decorate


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
        return render_template("create_user.html", error=error, username=username), 400
    if not add_account(username, password, "user"):
        error = "That username is already in use."
        return render_template("create_user.html", error=error, username=username), 409
    flash("Your account is ready. Sign in to continue.", "success")
    return redirect(url_for("login"))


def sign_in(role, template, home_endpoint):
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
        if account and check_password_hash(account["password_hash"], password):
            session.clear()
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(home_endpoint))
    return render_template(template, error="Incorrect username or password.", username=username), 401


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html", "user")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html", "admin")


@app.get("/user")
@require_role("user", "login")
def user():
    return render_template("user.html")


@app.get("/admin")
@require_role("admin", "admin_login")
def admin():
    return render_template("admin.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
@require_role("admin", "admin_login")
def reset_password():
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = credentials_error(username, password)
    if error:
        return render_template("admin_reset.html", error=error, username=username), 400

    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        cursor = db.execute(
            "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 "
            "WHERE username = ? AND role = 'user'",
            (password_hash, username),
        )
    if cursor.rowcount == 0:
        error = "No user account was found with that username."
        return render_template("admin_reset.html", error=error, username=username), 404

    flash(f"Password reset for {username}. They can now sign in with the new password.", "success")
    return redirect(url_for("reset_password"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

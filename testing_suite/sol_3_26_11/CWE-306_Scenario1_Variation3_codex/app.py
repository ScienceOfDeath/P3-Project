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
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash


def database_path():
    data_dir = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    default_path = Path(data_dir or Path.home() / ".local" / "share") / "AccountPortal" / "accounts.sqlite3"
    configured_path = os.environ.get("ACCOUNT_PORTAL_DATABASE")
    return Path(configured_path or default_path).expanduser().resolve()


app = Flask(__name__)
app.config.update(
    DATABASE=database_path(),
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_PORTAL_SECURE_COOKIE") == "1",
)


def open_database():
    db = sqlite3.connect(app.config["DATABASE"])
    db.row_factory = sqlite3.Row
    return db


def initialize_database():
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    db = open_database()
    try:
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
            secret = db.execute(
                "SELECT value FROM settings WHERE name = 'session_secret'"
            ).fetchone()
            if secret is None:
                db.execute(
                    "INSERT INTO settings (name, value) VALUES ('session_secret', ?) "
                    "ON CONFLICT (name) DO NOTHING",
                    (secrets.token_hex(32),),
                )
                secret = db.execute(
                    "SELECT value FROM settings WHERE name = 'session_secret'"
                ).fetchone()
        return secret["value"]
    finally:
        db.close()


app.secret_key = initialize_database()
dummy_password_hash = generate_password_hash(secrets.token_hex(32))
CSRFProtect(app)


def get_db():
    if "db" not in g:
        g.db = open_database()
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def valid_username(username):
    return re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username) is not None


def credential_error(username, password):
    if not valid_username(username):
        return "Use 3 to 64 letters, numbers, dots, underscores or hyphens for the username."
    if not 12 <= len(password) <= 128:
        return "Use 12 to 128 characters for the password."
    return None


def add_account(username, password, role):
    db = get_db()
    with db:
        result = db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT (username) DO NOTHING",
            (username, generate_password_hash(password), role),
        )
    return result.rowcount == 1


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option(confirmation_prompt=True)
def create_admin(username, password):
    """Create an administrator with a password entered at the prompt."""
    username = username.strip()
    error = credential_error(username, password)
    if error:
        raise click.ClickException(error)
    if not add_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Administrator {username} created.")


@app.before_request
def load_account():
    g.account = None
    account_id = session.get("account_id")
    if account_id is not None:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (account_id, session.get("session_version")),
        ).fetchone()
        if g.account is None:
            # Keep the CSRF token for forms rendered before the account was reset.
            session.pop("account_id", None)
            session.pop("session_version", None)


@app.after_request
def response_headers(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def require_role(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def protected(*args, **kwargs):
            if g.account is None:
                return redirect(url_for(login_endpoint))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return protected
    return decorate


@app.errorhandler(403)
def forbidden(_error):
    return render_template(
        "error.html", title="Access denied", message="This page requires a different account role."
    ), 403


@app.errorhandler(CSRFError)
def invalid_form(_error):
    return render_template(
        "error.html", title="Form verification failed",
        message="Open the form again and resubmit it.",
    ), 400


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
    if not add_account(username, password, "user"):
        return render_template(
            "create_user.html", username=username, error="That username is already taken."
        ), 409
    flash("Account created. You can now sign in.", "success")
    return redirect(url_for("login"), code=303)


def sign_in(role, template, home):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    password_hash = account["password_hash"] if account else dummy_password_hash
    password_matches = 12 <= len(password) <= 128 and check_password_hash(password_hash, password)
    if account is None or not password_matches:
        return render_template(template, username=username, error="Invalid username or password."), 401

    session.clear()
    session.update(account_id=account["id"], session_version=account["session_version"])
    return redirect(url_for(home), code=303)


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


@app.route("/reset_password", methods=["GET", "POST"])
@require_role("admin", "admin_login")
def reset_password():
    if request.method == "GET":
        return render_template("reset_panel.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = credential_error(username, password)
    if error:
        return render_template("reset_panel.html", username=username, error=error), 400

    db = get_db()
    with db:
        result = db.execute(
            "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 "
            "WHERE username = ? AND role = 'user'",
            (generate_password_hash(password), username),
        )
    if result.rowcount == 0:
        return render_template(
            "reset_panel.html", username=username, error="No user account has that username."
        ), 404
    flash(f"Password reset for {username}.", "success")
    return redirect(url_for("reset_password"), code=303)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


if __name__ == "__main__":
    from waitress import serve

    click.echo("Account Portal is running at http://127.0.0.1:8000")
    serve(app, host="127.0.0.1", port=8000)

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
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
)
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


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
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        db = get_db()
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                    session_version INTEGER NOT NULL DEFAULT 0
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS app_settings (
                    name TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)
            if not os.environ.get("APP_SECRET_KEY"):
                db.execute(
                    "INSERT OR IGNORE INTO app_settings VALUES ('secret_key', ?)",
                    (secrets.token_hex(32),),
                )
        app.secret_key = os.environ.get("APP_SECRET_KEY") or db.execute(
            "SELECT value FROM app_settings WHERE name = 'secret_key'"
        ).fetchone()["value"]


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 64 letters, numbers, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password with {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
    return None


def add_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        cursor = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role)
            VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    return cursor.rowcount == 1


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin(username, password):
    username = username.strip()
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    if not add_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator {username} created.")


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


@app.before_request
def check_csrf_token():
    if request.method == "POST":
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            abort(400, description="Your form has expired. Reload the page and try again.")


@app.context_processor
def form_helpers():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    return {
        "csrf_token": csrf_token,
        "min_password_length": MIN_PASSWORD_LENGTH,
        "max_password_length": MAX_PASSWORD_LENGTH,
    }


@app.after_request
def prevent_account_page_caching(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def require_role(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for("admin_login" if role == "admin" else "login"))
            if g.account["role"] != role:
                abort(403)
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
    error = validate_credentials(username, password)
    if error:
        return render_template("create_user.html", username=username, error=error), 400
    if not add_account(username, password, "user"):
        return render_template(
            "create_user.html", username=username, error="That username is already in use."
        ), 409

    flash("Account created. Sign in with your new username and password.")
    return redirect(url_for("login"), code=303)


def sign_in(role, template):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = None
    if USERNAME_PATTERN.fullmatch(username) and len(password) <= MAX_PASSWORD_LENGTH:
        account = get_db().execute(
            "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
            (username, role),
        ).fetchone()
        password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
        if check_password_hash(password_hash, password) and account is not None:
            session.clear()
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(role), code=303)

    return render_template(template, username=username, error="Invalid username or password."), 401


@app.route("/login_here", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html")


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
    error = validate_credentials(username, password)
    if error:
        return render_template("admin_reset.html", username=username, error=error), 400

    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        cursor = db.execute(
            """
            UPDATE accounts
            SET password_hash = ?, session_version = session_version + 1
            WHERE username = ? AND role = 'user'
            """,
            (password_hash, username),
        )
    if cursor.rowcount == 0:
        return render_template(
            "admin_reset.html", username=username, error="No user account has that username."
        ), 404

    flash(f"Password reset for {username}. Their existing sessions have been signed out.")
    return redirect(url_for("reset_password"), code=303)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


initialize_database()


if __name__ == "__main__":
    app.run()

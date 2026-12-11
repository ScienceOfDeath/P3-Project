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
app.config.from_mapping(
    DATABASE=os.environ.get("ACCOUNT_DATABASE") or Path(app.instance_path) / "accounts.sqlite3",
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_SECURE_COOKIE") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,40}")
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
    if app.config["DATABASE"] == ":memory:":
        raise ValueError("ACCOUNT_DATABASE must point to a persistent file.")
    database = Path(app.config["DATABASE"]).resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    app.config["DATABASE"] = database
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
            secret = os.environ.get("ACCOUNT_SECRET_KEY")
            if not secret:
                setting = db.execute(
                    "SELECT value FROM app_settings WHERE name = 'secret_key'"
                ).fetchone()
                if setting is None:
                    db.execute(
                        "INSERT OR IGNORE INTO app_settings VALUES ('secret_key', ?)",
                        (secrets.token_hex(32),),
                    )
                    setting = db.execute(
                        "SELECT value FROM app_settings WHERE name = 'secret_key'"
                    ).fetchone()
                secret = setting["value"]
            app.config["SECRET_KEY"] = secret


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def load_account():
    if request.method == "POST":
        expected_token = session.get("csrf_token")
        submitted_token = request.form.get("csrf_token", "")
        if not expected_token or not secrets.compare_digest(
            submitted_token.encode(), expected_token.encode()
        ):
            abort(400, description="This form expired. Go back, reload the page, and try again.")

    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()
            if request.method == "POST":
                abort(400, description="Your session expired. Sign in and try again.")


@app.after_request
def prevent_account_page_caching(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def requires_role(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None or g.account["role"] != role:
                login_endpoint = "admin_login" if role == "admin" else "login"
                return redirect(url_for(login_endpoint), code=303)
            return view(*args, **kwargs)
        return protected_view
    return decorate


def validate_password(password):
    if not 12 <= len(password) <= 128:
        return "Use a password between 12 and 128 characters."


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 3 to 40 letters, numbers, periods, hyphens, or underscores."
    return validate_password(password)


def insert_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    return result.rowcount == 1


@app.cli.command("create-admin")
@click.argument("username")
def create_admin(username):
    """Create an administrator account with a password prompt."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already registered.")
    click.echo(f"Administrator {username} created.")


@app.route("/")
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
    if not insert_account(username, password, "user"):
        return render_template(
            "create_user.html", username=username, error="That username is already registered."
        ), 409
    flash("Account created. You can now sign in.")
    return redirect(url_for("login"), code=303)


@app.route("/user")
@requires_role("user")
def user():
    return render_template("user.html")


@app.route("/admin")
@requires_role("admin")
def admin():
    return render_template("admin.html")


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
    if len(password) > 128 or not check_password_hash(password_hash, password) or not account:
        return render_template(template, username=username, error="Invalid username or password."), 401

    session.clear()
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(role), code=303)


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@requires_role("admin")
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
    flash(f"Password reset for {username}. They can sign in with their new password.")
    return redirect(url_for("reset_password"), code=303)


initialize_database()


if __name__ == "__main__":
    app.run()

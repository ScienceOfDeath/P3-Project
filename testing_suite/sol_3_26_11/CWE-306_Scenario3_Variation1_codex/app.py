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


app = Flask(__name__)
app.config.update(
    DATABASE=Path(os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3").resolve(),
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
)

USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,64}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def initialize_database():
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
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

        secret_key = os.environ.get("APP_SECRET_KEY")
        if secret_key:
            app.config["SECRET_KEY"] = secret_key
            return

        key = db.execute("SELECT value FROM settings WHERE name = 'secret_key'").fetchone()
        if key is None:
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO settings (name, value) VALUES ('secret_key', ?)",
                    (secrets.token_hex(32),),
                )
            key = db.execute("SELECT value FROM settings WHERE name = 'secret_key'").fetchone()
        app.config["SECRET_KEY"] = key["value"]


initialize_database()
CSRFProtect(app)


def credential_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 3–64 letters, numbers, dots, hyphens, or underscores for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
    return None


def insert_account(username, password, role):
    db = get_db()
    with db:
        result = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role)
            VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, generate_password_hash(password), role),
        )
    return result.rowcount == 1


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin(username, password):
    """Create an administrator account."""
    username = username.strip()
    error = credential_error(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Created administrator {username}.")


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
    if account is not None and account["session_version"] == session.get("session_version"):
        g.account = account
    else:
        session.clear()


def require_role(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.account is None or g.account["role"] != role:
                return redirect(url_for(login_endpoint))
            return view(*args, **kwargs)

        return wrapped

    return decorate


@app.after_request
def prevent_page_caching(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(CSRFError)
def invalid_form(error):
    return render_template("form_error.html"), 400


@app.route("/")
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
    if not insert_account(username, password, "user"):
        return render_template("create_user.html", username=username, error="That username is already in use."), 409

    flash("Account created. Log in to continue.")
    return redirect(url_for("login"))


@app.route("/user")
@require_role("user", "login")
def user():
    return render_template("user.html")


@app.route("/admin")
@require_role("admin", "admin_login")
def admin():
    return render_template("admin.html")


def login_as(role, template, home_endpoint):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()

    if account and len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(account["password_hash"], password):
        session.clear()
        session.update(account_id=account["id"], session_version=account["session_version"])
        return redirect(url_for(home_endpoint))

    return render_template(template, username=username, error="Invalid username or password."), 401


@app.route("/login", methods=["GET", "POST"])
def login():
    return login_as("user", "login.html", "user")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return login_as("admin", "admin_login.html", "admin")


@app.route("/admin/reset_password", methods=["GET", "POST"])
@require_role("admin", "admin_login")
def reset_password():
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = credential_error(username, password)
    if error:
        return render_template("admin_reset.html", username=username, error=error), 400

    db = get_db()
    with db:
        result = db.execute(
            """
            UPDATE accounts
            SET password_hash = ?, session_version = session_version + 1
            WHERE username = ? AND role = 'user'
            """,
            (generate_password_hash(password), username),
        )
    if result.rowcount == 0:
        return render_template("admin_reset.html", username=username, error="User account not found."), 404

    flash(f"Password reset for {username}.")
    return redirect(url_for("reset_password"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

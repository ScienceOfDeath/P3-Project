import os
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.update(
    DATABASE=Path(os.environ.get("DATABASE_PATH") or Path(app.instance_path) / "accounts.sqlite3"),
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

database_path = app.config["DATABASE"]
database_path.parent.mkdir(parents=True, exist_ok=True)
with closing(sqlite3.connect(database_path)) as connection, connection:
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
            session_version INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS settings (
            name TEXT PRIMARY KEY NOT NULL,
            value TEXT NOT NULL
        );
    """)
    app.secret_key = os.environ.get("SECRET_KEY")
    if not app.secret_key:
        connection.execute(
            "INSERT OR IGNORE INTO settings (name, value) VALUES ('secret_key', ?)",
            (secrets.token_hex(32),),
        )
        app.secret_key = connection.execute(
            "SELECT value FROM settings WHERE name = 'secret_key'"
        ).fetchone()[0]

USERNAME_PATTERN = r"[A-Za-z0-9_.-]{3,32}"
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error):
    database = g.pop("db", None)
    if database is not None:
        database.close()


def password_error(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password with {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."


def create_account(username, password, role):
    if not re.fullmatch(USERNAME_PATTERN, username):
        return "Use 3 to 32 letters, numbers, periods, underscores or hyphens for the username."
    error = password_error(password)
    if error:
        return error

    password_hash = generate_password_hash(password)
    database = get_db()
    with database:
        result = database.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    if result.rowcount == 0:
        return "That username is already taken."


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin(username, password):
    """Create an admin account."""
    error = create_account(username.strip(), password, "admin")
    if error:
        raise click.ClickException(error)
    click.echo(f"Admin account created for {username.strip()}.")


@app.before_request
def load_account_and_check_csrf():
    if request.method == "POST":
        token = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token.encode(), submitted.encode()):
            abort(400, description="The form expired. Reload the page and try again.")

    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


@app.context_processor
def form_helpers():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    return {
        "csrf_token": csrf_token,
        "username_pattern": USERNAME_PATTERN.replace("-", r"\-"),
        "min_password_length": MIN_PASSWORD_LENGTH,
        "max_password_length": MAX_PASSWORD_LENGTH,
    }


@app.after_request
def prevent_caching_account_pages(response):
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    if g.account:
        return redirect(url_for(g.account["role"]))
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        error = create_account(username, request.form.get("password", ""), "user")
        if not error:
            flash("Account created. You can now sign in.", "success")
            return redirect(url_for("login"))
    return render_template("create_user.html", error=error, username=username)


def sign_in(role, template):
    error = None
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
            (username, role),
        ).fetchone()
        if len(password) <= MAX_PASSWORD_LENGTH:
            password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
            if check_password_hash(password_hash, password) and account:
                session.clear()
                session["account_id"] = account["id"]
                session["session_version"] = account["session_version"]
                return redirect(url_for(role))
        error = "Username or password is incorrect."
    return render_template(template, error=error, username=username)


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html")


@app.get("/user")
def user():
    if not g.account or g.account["role"] != "user":
        return redirect(url_for("login"))
    return render_template("user.html")


@app.get("/admin")
def admin():
    if not g.account or g.account["role"] != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not g.account or g.account["role"] != "admin":
        return redirect(url_for("admin_login"))

    error = None
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = password_error(password)
        if not error:
            password_hash = generate_password_hash(password)
            database = get_db()
            with database:
                result = database.execute(
                    """
                    UPDATE accounts
                    SET password_hash = ?, session_version = session_version + 1
                    WHERE username = ? AND role = 'user'
                    """,
                    (password_hash, username),
                )
            if result.rowcount:
                flash(f"Password reset for {username}. Their existing sessions have expired.", "success")
                return redirect(url_for("reset_password"))
            error = "No user account matches that username."
    return render_template("admin_reset.html", error=error, username=username)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import timedelta
from hmac import compare_digest
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.update(
    DATABASE=Path(os.environ.get("ACCOUNT_DATABASE", Path(app.instance_path) / "accounts.sqlite3")).resolve(),
    MAX_CONTENT_LENGTH=16 * 1024,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_HTTPS") == "1",
)
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,31}")
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def initialize_storage():
    database = app.config["DATABASE"]
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.executescript("""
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
        connection.execute(
            "INSERT OR IGNORE INTO settings (name, value) VALUES ('session_key', ?)",
            (secrets.token_hex(32),),
        )
        app.secret_key = connection.execute(
            "SELECT value FROM settings WHERE name = 'session_key'"
        ).fetchone()[0]


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error):
    database = g.pop("db", None)
    if database is not None:
        database.close()


@app.before_request
def load_account_and_check_csrf():
    g.account = None
    if "account_id" in session:
        account = get_db().execute(
            "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
            (session["account_id"],),
        ).fetchone()
        if account is not None and account["session_version"] == session.get("session_version"):
            g.account = account
        else:
            session.clear()

    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not compare_digest(expected.encode(), submitted.encode()):
            abort(400, description="This form has expired. Go back, reload the page, and try again.")


@app.context_processor
def form_helpers():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    return {"csrf_token": csrf_token}


@app.after_request
def prevent_account_page_caching(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def account_input_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 3 to 32 letters, numbers, dots, underscores or hyphens. Start with a letter or number."
    if not 8 <= len(password) <= 128:
        return "Use 8 to 128 characters for the password."
    return None


def insert_account(username, password, role):
    password_hash = generate_password_hash(password)
    database = get_db()
    with database:
        result = database.execute(
            """INSERT INTO accounts (username, password_hash, role)
               VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING""",
            (username, password_hash, role),
        )
    return result.rowcount == 1


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin(username, password):
    """Create an admin account."""
    username = username.strip()
    error = account_input_error(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin account created for {username}.")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "GET":
        return render_template("create_user.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = account_input_error(username, password)
    if error:
        return render_template("create_user.html", username=username, error=error), 400
    if not insert_account(username, password, "user"):
        return render_template("create_user.html", username=username, error="That username is already taken."), 409

    flash("Your account is ready. Sign in with your new credentials.")
    return redirect(url_for("login"))


def sign_in(role, template):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if USERNAME_PATTERN.fullmatch(username) and 8 <= len(password) <= 128:
        account = get_db().execute(
            """SELECT id, password_hash, session_version FROM accounts
               WHERE username = ? AND role = ?""",
            (username, role),
        ).fetchone()
        password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
        if check_password_hash(password_hash, password) and account is not None:
            session.clear()
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(role))

    return render_template(template, username=username, error="Incorrect username or password."), 401


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html")


@app.route("/user")
def user():
    if g.account is None or g.account["role"] != "user":
        return redirect(url_for("login"))
    return render_template("user.html")


@app.route("/admin")
def admin():
    if g.account is None or g.account["role"] != "admin":
        return redirect(url_for("admin_login"))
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
    error = account_input_error(username, password)
    if error:
        return render_template("admin_reset.html", username=username, error=error), 400

    database = get_db()
    password_hash = generate_password_hash(password)
    with database:
        result = database.execute(
            """UPDATE accounts SET password_hash = ?, session_version = session_version + 1
               WHERE username = ? AND role = 'user'""",
            (password_hash, username),
        )
    if result.rowcount == 0:
        return render_template(
            "admin_reset.html", username=username, error="No user account matches that username."
        ), 404

    flash(f"Password reset for {username}. They can now sign in with the new password.")
    return redirect(url_for("reset_password"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


initialize_storage()


if __name__ == "__main__":
    app.run()

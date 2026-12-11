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
app.config.from_mapping(
    DATABASE=Path(
        os.environ.get("APP_DATABASE", Path(app.instance_path) / "accounts.sqlite3")
    ).resolve(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)


def connect_database():
    db = sqlite3.connect(app.config["DATABASE"])
    db.row_factory = sqlite3.Row
    return db


def initialize_database():
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    with closing(connect_database()) as db, db:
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
            CREATE TABLE IF NOT EXISTS settings (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        db.execute(
            "INSERT OR IGNORE INTO settings (name, value) VALUES ('secret_key', ?)",
            (secrets.token_hex(32),),
        )
        return db.execute(
            "SELECT value FROM settings WHERE name = 'secret_key'"
        ).fetchone()["value"]


app.secret_key = initialize_database()
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def get_db():
    if "db" not in g:
        g.db = connect_database()
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def load_account_and_check_csrf():
    g.account = None
    if "account_id" in session:
        account = get_db().execute(
            "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
            (session["account_id"],),
        ).fetchone()
        if account and account["session_version"] == session.get("session_version"):
            g.account = account
        else:
            session.clear()

    if request.method == "POST":
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(
            expected.encode("utf-8"), supplied.encode("utf-8")
        ):
            abort(400, description="Open the form again and retry your submission.")


def require_role(role):
    if g.account is None:
        return redirect(url_for("admin_login" if role == "admin" else "login"))
    if g.account["role"] != role:
        abort(403)
    return None


def account_input_error(username, password):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", username):
        return "Use 1–64 letters, numbers, periods, underscores, or hyphens for the username."
    if not 12 <= len(password) <= 128:
        return "Use a password with 12–128 characters."
    return None


def insert_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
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
    """Create an administrator account with a password entered at the prompt."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = account_input_error(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Administrator {username} created.")


@app.get("/")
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
        return render_template(
            "create_user.html", username=username, error="That username is already taken."
        ), 409
    flash("Account created. You can now sign in.")
    return redirect(url_for("login"), code=303)


def login_page(role, template):
    if request.method == "GET":
        if g.account and g.account["role"] == role:
            return redirect(url_for(role))
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
    if len(password) <= 128 and check_password_hash(password_hash, password) and account:
        session.clear()
        session["account_id"] = account["id"]
        session["session_version"] = account["session_version"]
        return redirect(url_for(role), code=303)
    return render_template(
        template, username=username, error="Wrong username or password."
    ), 401


@app.route("/login", methods=["GET", "POST"])
def login():
    return login_page("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return login_page("admin", "admin_login.html")


@app.get("/user")
def user():
    denied = require_role("user")
    if denied is not None:
        return denied
    return render_template("user.html")


@app.get("/admin")
def admin():
    denied = require_role("admin")
    if denied is not None:
        return denied
    return render_template("admin.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    denied = require_role("admin")
    if denied is not None:
        return denied
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = account_input_error(username, password)
    if error:
        return render_template("admin_reset.html", username=username, error=error), 400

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
            "admin_reset.html", username=username, error="User account not found."
        ), 404
    flash(f"Password changed for {username}.")
    return redirect(url_for("reset_password"), code=303)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


if __name__ == "__main__":
    app.run()

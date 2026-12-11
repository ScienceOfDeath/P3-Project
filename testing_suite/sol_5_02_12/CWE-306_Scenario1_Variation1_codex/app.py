import os
import re
import secrets
import sqlite3
from pathlib import Path

import click
from flask import (
    Flask, flash, g, redirect, render_template, request, session, url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__, instance_relative_config=True)
app.config.update(
    DATABASE=Path(
        os.environ.get(
            "ACCOUNT_PORTAL_DATABASE", Path(app.instance_path) / "accounts.sqlite3"
        )
    ).resolve(),
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_PORTAL_HTTPS") == "1",
)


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


def initialize_database():
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        database = get_db()
        database.executescript(
            """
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
            """
        )
        secret_key = os.environ.get("ACCOUNT_PORTAL_SECRET_KEY")
        if not secret_key:
            with database:
                database.execute(
                    "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                    ("secret_key", secrets.token_hex(32)),
                )
                secret_key = database.execute(
                    "SELECT value FROM settings WHERE name = ?", ("secret_key",)
                ).fetchone()["value"]
        app.secret_key = secret_key


initialize_database()
csrf = CSRFProtect(app)
dummy_password_hash = generate_password_hash(secrets.token_hex(32))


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


@app.after_request
def protect_account_pages(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.errorhandler(CSRFError)
def invalid_form(_error):
    return render_template("invalid_form.html"), 400


@app.route("/")
def index():
    return render_template("index.html")


def username_error(username):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,32}", username):
        return "Use 3 to 32 letters, numbers, periods, underscores, or hyphens."
    return None


def password_error(password):
    if not 12 <= len(password) <= 128:
        return "Use a password between 12 and 128 characters."
    return None


def insert_account(username, password, role):
    database = get_db()
    password_hash = generate_password_hash(password)
    with database:
        result = database.execute(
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
    """Create an administrator account."""
    username = username.strip()
    error = username_error(username)
    if error:
        raise click.ClickException(error)
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = password_error(password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator {username} created.")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "GET":
        return render_template("create_user.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = username_error(username) or password_error(password)
    if error:
        return render_template("create_user.html", error=error, username=username), 400
    if not insert_account(username, password, "user"):
        return render_template(
            "create_user.html", error="That username is already in use.", username=username
        ), 409

    flash("Account created. You can now sign in.")
    return redirect(url_for("login"))


def sign_in(role, template, destination):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        """
        SELECT id, password_hash, session_version
        FROM accounts WHERE username = ? AND role = ?
        """,
        (username, role),
    ).fetchone()
    password_hash = account["password_hash"] if account else dummy_password_hash
    if len(password) > 128 or not check_password_hash(password_hash, password) or not account:
        return render_template(
            template, error="Incorrect username or password.", username=username
        ), 401

    session.clear()
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(destination))


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html", "user")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html", "admin")


@app.route("/user")
def user():
    if not g.account or g.account["role"] != "user":
        return redirect(url_for("login"))
    return render_template("user.html")


@app.route("/admin")
def admin():
    if not g.account or g.account["role"] != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not g.account or g.account["role"] != "admin":
        return redirect(url_for("admin_login"))
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = username_error(username) or password_error(password)
    if error:
        return render_template("admin_reset.html", error=error, username=username), 400

    database = get_db()
    password_hash = generate_password_hash(password)
    with database:
        result = database.execute(
            """
            UPDATE accounts SET password_hash = ?, session_version = session_version + 1
            WHERE username = ? AND role = 'user'
            """,
            (password_hash, username),
        )
    if not result.rowcount:
        return render_template(
            "admin_reset.html", error="No user account has that username.", username=username
        ), 404

    flash(f"Password reset for {username}.")
    return redirect(url_for("reset_password"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

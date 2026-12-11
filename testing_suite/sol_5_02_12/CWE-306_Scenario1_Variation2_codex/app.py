import os
import re
import secrets
import sqlite3
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
SCHEMA = """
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

app = Flask(__name__)
data_dir = Path(os.environ.get("APP_DATA_DIR") or app.instance_path).resolve()
app.config.update(
    DATABASE=data_dir / "accounts.sqlite3",
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=16 * 1024,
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


def init_db():
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        with db:
            db.execute(
                "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                ("session_secret", secrets.token_hex(32)),
            )
            app.secret_key = db.execute(
                "SELECT value FROM settings WHERE name = ?", ("session_secret",)
            ).fetchone()["value"]


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1–64 letters, numbers, periods, underscores, or hyphens for the username."
    if not 8 <= len(password) <= 128:
        return "Use a password between 8 and 128 characters."
    return None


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
@click.password_option()
def create_admin(username, password):
    """Create an administrator account."""
    username = username.strip()
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Administrator {username} created.")


@app.before_request
def prepare_request():
    if request.endpoint == "static":
        return
    if request.method == "POST":
        token = session.get("csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token.encode(), submitted.encode()):
            abort(400, description="This form expired or is invalid. Reload the page and try again.")
    session.setdefault("csrf_token", secrets.token_urlsafe(32))

    g.account = None
    if "account_id" in session:
        account = get_db().execute(
            "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
            (session["account_id"],),
        ).fetchone()
        if account is not None and account["session_version"] == session.get("version"):
            g.account = account
        else:
            session.pop("account_id", None)
            session.pop("version", None)


@app.after_request
def prevent_page_caching(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if g.account is not None:
        return redirect(url_for(g.account["role"]))
    if request.method == "GET":
        return render_template("create_user.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = validate_credentials(username, password)
    if error:
        return render_template("create_user.html", username=username, error=error), 400
    if not insert_account(username, password, "user"):
        error = "That username is already taken."
        return render_template("create_user.html", username=username, error=error), 409
    flash("Account created. You can now sign in.", "success")
    return redirect(url_for("login"), code=303)


def require_role(role):
    if g.account is None:
        return redirect(url_for("admin_login" if role == "admin" else "login"))
    if g.account["role"] != role:
        abort(403)
    return None


@app.route("/user")
def user():
    return require_role("user") or render_template("user.html")


@app.route("/admin")
def admin():
    return require_role("admin") or render_template("admin.html")


def sign_in(role, template):
    if g.account is not None:
        return redirect(url_for(g.account["role"]))
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    password_hash = account["password_hash"] if account is not None else DUMMY_PASSWORD_HASH
    valid_password = 8 <= len(password) <= 128 and check_password_hash(password_hash, password)
    if account is None or not valid_password:
        error = "The username or password is incorrect."
        return render_template(template, username=username, error=error), 401

    session.clear()
    session["account_id"] = account["id"]
    session["version"] = account["session_version"]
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


@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    denied = require_role("admin")
    if denied is not None:
        return denied
    if request.method == "GET":
        return render_template("reset_panel.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = validate_credentials(username, password)
    if error:
        return render_template("reset_panel.html", username=username, error=error), 400

    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            """
            UPDATE accounts SET password_hash = ?, session_version = session_version + 1
            WHERE username = ? AND role = 'user'
            """,
            (password_hash, username),
        )
    if result.rowcount == 0:
        error = "No regular user account was found with that username."
        return render_template("reset_panel.html", username=username, error=error), 404

    flash(f"Password reset for {username}. Their existing sessions have been signed out.", "success")
    return redirect(url_for("admin"), code=303)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def error_page(error):
    return render_template("error.html", error=error), error.code


init_db()
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))

if __name__ == "__main__":
    app.run()

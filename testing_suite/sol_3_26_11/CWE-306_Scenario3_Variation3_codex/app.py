import os
import re
import secrets
import sqlite3
from pathlib import Path

import click
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,64}")
USERNAME_ERROR = "Use 3 to 64 letters, numbers, periods, underscores, or hyphens."
PASSWORD_ERROR = "Use a password between 12 and 128 characters."


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def initialize_database():
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    db = get_db()
    with db:
        db.executescript(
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
        setting = db.execute(
            "SELECT value FROM settings WHERE name = 'session_key'"
        ).fetchone()
        if setting is None:
            db.execute(
                "INSERT OR IGNORE INTO settings VALUES ('session_key', ?)",
                (secrets.token_hex(32),),
            )
            setting = db.execute(
                "SELECT value FROM settings WHERE name = 'session_key'"
            ).fetchone()
    app.secret_key = setting["value"]


def credentials_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return USERNAME_ERROR
    if not 12 <= len(password) <= 128:
        return PASSWORD_ERROR
    return None


def add_account(username, password, role):
    db = get_db()
    with db:
        result = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role)
            VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING
            """,
            (username, generate_password_hash(password), role),
        )
    return result.rowcount == 1


def csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


app = Flask(__name__)
app.config.from_mapping(
    DATABASE=Path(os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3").resolve(),
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIE") == "1",
)
app.teardown_appcontext(close_db)
app.jinja_env.globals["csrf_token"] = csrf_token

with app.app_context():
    initialize_database()

# Keep the password-checking cost comparable when a username does not exist.
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


@app.before_request
def load_account():
    g.account = None
    account_id = session.get("account_id")
    if account_id is not None:
        g.account = get_db().execute(
            "SELECT id, username, role, session_version FROM accounts "
            "WHERE id = ? AND session_version = ?",
            (account_id, session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


@app.before_request
def check_csrf():
    if request.method == "POST" and request.endpoint is not None:
        expected = session.get("_csrf_token")
        supplied = request.form.get("_csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            abort(400, description="This form has expired. Go back, reload the page, and try again.")


@app.after_request
def prevent_page_caching(response):
    if response.mimetype == "text/html":
        response.cache_control.no_store = True
    return response


@app.cli.command("create-admin")
@click.argument("username")
def create_admin(username):
    """Create an administrator account."""
    username = username.strip()
    if not USERNAME_PATTERN.fullmatch(username):
        raise click.ClickException(USERNAME_ERROR)
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    if error := credentials_error(username, password):
        raise click.ClickException(error)
    if not add_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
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
    if error := credentials_error(username, password):
        return render_template("create_user.html", username=username, error=error), 400
    if not add_account(username, password, "user"):
        return render_template(
            "create_user.html", username=username, error="That username is already in use."
        ), 409
    flash("Account created. Sign in with your new account.")
    return redirect(url_for("login"))


def sign_in(role, template, destination):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
    if len(password) > 128 or not check_password_hash(password_hash, password) or account is None:
        return render_template(template, username=username, error="Invalid username or password."), 401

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


@app.get("/user")
def user():
    if g.account is None or g.account["role"] != "user":
        return redirect(url_for("login"))
    return render_template("user.html", username=g.account["username"])


def require_admin():
    if g.account is None:
        return redirect(url_for("admin_login"))
    if g.account["role"] != "admin":
        abort(403)
    return None


@app.get("/admin")
def admin():
    if response := require_admin():
        return response
    return render_template("admin.html", username=g.account["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if response := require_admin():
        return response
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if error := credentials_error(username, password):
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
        return render_template(
            "admin_reset.html", username=username, error="No user account matches that username."
        ), 404

    flash(f"Password updated for {username}.")
    return redirect(url_for("reset_password"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

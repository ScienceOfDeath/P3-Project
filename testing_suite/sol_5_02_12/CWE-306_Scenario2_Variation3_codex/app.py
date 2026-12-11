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


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex())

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
app.config.from_mapping(
    DATABASE=Path(os.environ.get("APP_DATABASE", Path(app.instance_path) / "accounts.sqlite3")).resolve(),
    SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIE") == "1",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=16 * 1024,
)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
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
        db.executescript(SCHEMA)
        if not app.config["SECRET_KEY"]:
            with db:
                db.execute(
                    "INSERT INTO settings (name, value) VALUES ('session_key', ?) "
                    "ON CONFLICT(name) DO NOTHING",
                    (secrets.token_hex(32),),
                )
                app.config["SECRET_KEY"] = db.execute(
                    "SELECT value FROM settings WHERE name = 'session_key'"
                ).fetchone()["value"]


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1–64 letters (A–Z), digits, underscores, periods, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
    return None


def insert_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT(username) DO NOTHING",
            (username, password_hash, role),
        )
    return result.rowcount == 1


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin(username, password):
    """Create an administrator account."""
    username = username.strip()
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin account created for {username}.")


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals.update(
    csrf_token=csrf_token,
    min_password_length=MIN_PASSWORD_LENGTH,
    max_password_length=MAX_PASSWORD_LENGTH,
)


@app.before_request
def load_account_and_check_csrf():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()

    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, description="This form has expired. Reload the page and try again.")


@app.after_request
def set_cache_control(response):
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
    return response


def role_required(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for(login_endpoint))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped_view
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
        return render_template("create_user.html", error=error, username=username), 400
    if not insert_account(username, password, "user"):
        return render_template(
            "create_user.html", error="That username is already taken.", username=username,
        ), 409
    flash("Your account is ready. Sign in to continue.")
    return redirect(url_for("login"))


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
    if len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(password_hash, password) and account:
        session.clear()
        session["account_id"] = account["id"]
        session["session_version"] = account["session_version"]
        return redirect(url_for(role))

    return render_template(template, error="Wrong username or password.", username=username), 401


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html")


@app.get("/user")
@role_required("user", "login")
def user():
    return render_template("user.html", username=g.account["username"])


@app.get("/admin")
@role_required("admin", "admin_login")
def admin():
    return render_template("admin.html", username=g.account["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@role_required("admin", "admin_login")
def reset_password():
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = validate_credentials(username, password)
    if error:
        return render_template("admin_reset.html", error=error, username=username), 400

    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 "
            "WHERE username = ? AND role = 'user'",
            (password_hash, username),
        )
    if result.rowcount == 0:
        return render_template(
            "admin_reset.html", error="No user account was found with that username.", username=username,
        ), 404

    flash(f"Password changed for {username}. The user can sign in with their new password.")
    return redirect(url_for("reset_password"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


initialize_database()

if __name__ == "__main__":
    app.run()

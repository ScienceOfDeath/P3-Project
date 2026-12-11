import os
import secrets
import sqlite3
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


MAX_USERNAME_LENGTH = 64
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256

app = Flask(__name__)
app.config.update(
    DATABASE=Path(os.environ.get("APP_DATABASE", Path(app.instance_path) / "accounts.sqlite3")).resolve(),
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIE") == "1",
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
        db.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                session_version INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings (
                name TEXT PRIMARY KEY NOT NULL,
                value TEXT NOT NULL
            );
        """)
        with db:
            db.execute(
                "INSERT OR IGNORE INTO settings (name, value) VALUES ('secret_key', ?)",
                (secrets.token_hex(32),),
            )
            app.secret_key = os.environ.get("APP_SECRET_KEY") or db.execute(
                "SELECT value FROM settings WHERE name = 'secret_key'"
            ).fetchone()["value"]


def credential_error(username, password):
    if not username or len(username) > MAX_USERNAME_LENGTH:
        return f"Enter a username of 1 to {MAX_USERNAME_LENGTH} characters."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Enter a password of {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
    return None


def add_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        return db.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash, role),
        ).rowcount == 1


@app.cli.command("create-admin")
@click.argument("username")
def create_admin(username):
    """Create an admin account and prompt for its password."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = credential_error(username, password)
    if error:
        raise click.ClickException(error)
    if not add_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Admin account created for {username}.")


@app.context_processor
def form_settings():
    return {
        "csrf_token": csrf_token,
        "max_username_length": MAX_USERNAME_LENGTH,
        "min_password_length": MIN_PASSWORD_LENGTH,
        "max_password_length": MAX_PASSWORD_LENGTH,
    }


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.before_request
def load_account_and_validate_form():
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, description="This form has expired. Reload the page and submit it again.")

    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


@app.after_request
def prevent_caching(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def role_required(role, login_endpoint):
    if g.account is None:
        return redirect(url_for(login_endpoint))
    if g.account["role"] != role:
        abort(403)
    return None


@app.get("/")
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
        return render_template("create_user.html", error=error, username=username), 400
    if not add_account(username, password, "user"):
        return render_template(
            "create_user.html", error="That username is already in use.", username=username,
        ), 409

    flash("Account created. You can now sign in.")
    return redirect(url_for("login"), code=303)


def sign_in(role, template):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = None
    if 0 < len(username) <= MAX_USERNAME_LENGTH and 0 < len(password) <= MAX_PASSWORD_LENGTH:
        account = get_db().execute(
            "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
            (username, role),
        ).fetchone()
    if account is None or not check_password_hash(account["password_hash"], password):
        return render_template(template, error="Wrong username or password.", username=username), 401

    session.clear()
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(role), code=303)


@app.route("/login_here", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html")


@app.get("/user")
def user():
    access_response = role_required("user", "login")
    if access_response is not None:
        return access_response
    return render_template("user.html")


@app.get("/admin")
def admin():
    access_response = role_required("admin", "admin_login")
    if access_response is not None:
        return access_response
    return render_template("admin.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    access_response = role_required("admin", "admin_login")
    if access_response is not None:
        return access_response
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = credential_error(username, password)
    if error:
        return render_template("admin_reset.html", error=error, username=username), 400

    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        updated = db.execute(
            """
            UPDATE accounts
            SET password_hash = ?, session_version = session_version + 1
            WHERE username = ? AND role = 'user'
            """,
            (password_hash, username),
        ).rowcount
    if not updated:
        return render_template(
            "admin_reset.html", error="No user account has that username.", username=username,
        ), 404

    flash(f"Password reset for {username}.")
    return redirect(url_for("reset_password"), code=303)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


initialize_database()

if __name__ == "__main__":
    app.run()

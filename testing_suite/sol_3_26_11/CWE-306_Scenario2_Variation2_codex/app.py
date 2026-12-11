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


app = Flask(
    __name__,
    instance_path=os.environ.get("ACCOUNT_INSTANCE_PATH") or None,
)
app.config.update(
    DATABASE=Path(app.instance_path) / "accounts.sqlite3",
    MAX_CONTENT_LENGTH=32 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_SECURE_COOKIES") == "1",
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


def initialize_database():
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    with app.app_context():
        db = get_db()
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                    session_version INTEGER NOT NULL DEFAULT 0
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    name TEXT PRIMARY KEY NOT NULL,
                    value TEXT NOT NULL
                )
            """)
            db.execute(
                "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                ("secret_key", secrets.token_hex(32)),
            )
            app.secret_key = db.execute(
                "SELECT value FROM settings WHERE name = ?", ("secret_key",)
            ).fetchone()["value"]


def validate_credentials(username, password):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username):
        return "Use 1 to 64 letters, numbers, dots, underscores, or hyphens for the username."
    if not 12 <= len(password) <= 128:
        return "Use a password between 12 and 128 characters."
    return None


def add_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )


@app.cli.command("create-admin")
@click.argument("username")
def create_admin(username):
    """Create an administrator account."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    try:
        add_account(username, password, "admin")
    except sqlite3.IntegrityError as exc:
        raise click.ClickException("That username is already taken.") from exc
    click.echo(f"Administrator {username} created.")


@app.context_processor
def template_helpers():
    return {"csrf_token": csrf_token}


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


@app.before_request
def load_account():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
            (session["account_id"],),
        ).fetchone()
        if g.account is None or g.account["session_version"] != session.get("session_version"):
            session.clear()
            g.account = None

    if request.method == "POST":
        expected = session.get("_csrf")
        submitted = request.form.get("_csrf", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400)


@app.errorhandler(400)
def bad_request(_error):
    return render_template(
        "error.html",
        heading="Request could not be completed",
        message="Open the form again and resubmit it.",
    ), 400


@app.errorhandler(403)
def forbidden(_error):
    return render_template(
        "error.html",
        heading="Access denied",
        message="Sign in with an account that has access to this page.",
    ), 403


@app.after_request
def prevent_page_caching(response):
    if response.mimetype == "text/html":
        response.cache_control.no_store = True
    return response


def require_role(role):
    def decorator(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for("admin_login" if role == "admin" else "login"))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return protected_view

    return decorator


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

    try:
        add_account(username, password, "user")
    except sqlite3.IntegrityError:
        return render_template(
            "create_user.html", username=username, error="That username is already taken."
        ), 409

    flash("Account created. Sign in to continue.")
    return redirect(url_for("login"))


@app.route("/user")
@require_role("user")
def user():
    return render_template("user.html")


@app.route("/admin")
@require_role("admin")
def admin():
    return render_template("admin.html")


def sign_in(role, template, destination):
    if request.method == "GET":
        if g.account is not None and g.account["role"] == role:
            return redirect(url_for(destination))
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    password_hash = account["password_hash"] if account is not None else DUMMY_PASSWORD_HASH
    if len(password) > 128 or not check_password_hash(password_hash, password) or account is None:
        return render_template(
            template, username=username, error="Username or password is incorrect."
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


@app.post("/logout")
def logout():
    session.clear()
    flash("You have signed out.")
    return redirect(url_for("index"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
@require_role("admin")
def reset_password():
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = validate_credentials(username, password)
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
            "admin_reset.html", username=username, error="No user account has that username."
        ), 404

    flash(f"Password reset for {username}. The user has been signed out.")
    return redirect(url_for("reset_password"))


DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))
initialize_database()

if __name__ == "__main__":
    app.run()

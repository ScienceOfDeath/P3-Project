import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request,
    session, url_for,
)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


PASSWORD_MINIMUM = 12
PASSWORD_MAXIMUM = 128


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.environ.get("APP_DATABASE", Path(app.instance_path) / "accounts.sqlite3"),
        MAX_CONTENT_LENGTH=16 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_HTTPS") == "1",
    )
    if config is not None:
        app.config.update(config)
    if not app.config["DATABASE"] or app.config["DATABASE"] == ":memory:":
        raise ValueError("DATABASE must be a path to a persistent SQLite file.")
    app.config["DATABASE"] = Path(app.config["DATABASE"]).resolve()

    app.teardown_appcontext(close_database)
    app.before_request(load_account)
    app.context_processor(form_context)
    app.register_error_handler(403, forbidden)
    app.after_request(prevent_caching)
    app.cli.add_command(create_admin)

    for path, view, methods in (
        ("/", index, ["GET"]),
        ("/create_user", create_user, ["GET", "POST"]),
        ("/login", login, ["GET", "POST"]),
        ("/admin_login", admin_login, ["GET", "POST"]),
        ("/user", user, ["GET"]),
        ("/admin", admin, ["GET"]),
        ("/admin/reset_password", reset_password, ["GET", "POST"]),
        ("/logout", logout, ["POST"]),
    ):
        app.add_url_rule(path, view_func=view, methods=methods)

    with app.app_context():
        initialize_database()
    return app


def get_database():
    if "database" not in g:
        g.database = sqlite3.connect(current_app.config["DATABASE"])
        g.database.row_factory = sqlite3.Row
    return g.database


def close_database(_error=None):
    database = g.pop("database", None)
    if database is not None:
        database.close()


def initialize_database():
    Path(current_app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    database = get_database()
    database.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
            session_version INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS app_settings (
            name TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
    """)
    if not current_app.secret_key:
        with database:
            database.execute(
                "INSERT OR IGNORE INTO app_settings (name, value) VALUES ('secret_key', ?)",
                (secrets.token_hex(32),),
            )
        current_app.secret_key = database.execute(
            "SELECT value FROM app_settings WHERE name = 'secret_key'"
        ).fetchone()["value"]
    current_app.extensions["dummy_password_hash"] = generate_password_hash(secrets.token_hex(32))


def username_error(username):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username):
        return "Use 1 to 64 letters, numbers, periods, underscores, or hyphens for the username."


def password_error(password):
    if not PASSWORD_MINIMUM <= len(password) <= PASSWORD_MAXIMUM:
        return f"Use {PASSWORD_MINIMUM} to {PASSWORD_MAXIMUM} characters for the password."


def add_account(username, password, role):
    database = get_database()
    with database:
        result = database.execute(
            """INSERT INTO accounts (username, password_hash, role)
               VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING""",
            (username, generate_password_hash(password), role),
        )
    return result.rowcount == 1


@click.command("create-admin")
@click.argument("username")
@with_appcontext
def create_admin(username):
    """Create an administrator with a password entered at the prompt."""
    username = username.strip()
    error = username_error(username)
    if error:
        raise click.ClickException(error)

    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = password_error(password)
    if error:
        raise click.ClickException(error)
    if not add_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator {username} created.")


def load_account():
    g.account = None
    if "account_id" in session:
        account = get_database().execute(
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
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            return render_template(
                "error.html", heading="Form expired", message="Open the form again and resubmit it."
            ), 400


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def form_context():
    return {
        "csrf_token": csrf_token,
        "password_minimum": PASSWORD_MINIMUM,
        "password_maximum": PASSWORD_MAXIMUM,
    }


def forbidden(_error):
    return render_template(
        "error.html", heading="Access denied", message="This page requires a different account role."
    ), 403


def prevent_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def require_role(role):
    def decorate(view):
        @wraps(view)
        def guarded_view():
            if g.account is None:
                return redirect(url_for("admin_login" if role == "admin" else "login"))
            if g.account["role"] != role:
                abort(403)
            return view()
        return guarded_view
    return decorate


def index():
    if g.account:
        return redirect(url_for(g.account["role"]))
    return render_template("index.html")


def create_user():
    if g.account:
        return redirect(url_for(g.account["role"]))
    if request.method == "GET":
        return render_template("create_user.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = username_error(username) or password_error(password)
    if error:
        return render_template("create_user.html", username=username, error=error), 400
    if not add_account(username, password, "user"):
        return render_template(
            "create_user.html", username=username, error="That username is already in use."
        ), 409
    flash("Account created. You can now sign in.")
    return redirect(url_for("login"), code=303)


def sign_in(role, template):
    if g.account and g.account["role"] == role:
        return redirect(url_for(role))
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_database().execute(
        "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
        (username, role),
    ).fetchone()
    password_hash = (
        account["password_hash"] if account else current_app.extensions["dummy_password_hash"]
    )
    if len(password) > PASSWORD_MAXIMUM or not check_password_hash(password_hash, password) or account is None:
        return render_template(template, username=username, error="Wrong username or password."), 401

    session.clear()
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(role), code=303)


def login():
    return sign_in("user", "login.html")


def admin_login():
    return sign_in("admin", "admin_login.html")


@require_role("user")
def user():
    return render_template("user.html")


@require_role("admin")
def admin():
    return render_template("admin.html")


@require_role("admin")
def reset_password():
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = username_error(username) or password_error(password)
    if error:
        return render_template("admin_reset.html", username=username, error=error), 400

    database = get_database()
    with database:
        result = database.execute(
            """UPDATE accounts SET password_hash = ?, session_version = session_version + 1
               WHERE username = ? AND role = 'user'""",
            (generate_password_hash(password), username),
        )
    if result.rowcount == 0:
        return render_template(
            "admin_reset.html", username=username, error="No user account has that username."
        ), 404

    flash(f"Password reset for {username}. Their existing sessions have been signed out.")
    return redirect(url_for("reset_password"), code=303)


def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


app = create_app()

if __name__ == "__main__":
    app.run()

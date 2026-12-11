import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from flask.cli import with_appcontext
from flask_wtf import CSRFProtect
from flask_wtf.csrf import CSRFError
from werkzeug.security import check_password_hash, generate_password_hash


def create_app():
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("APP_DATABASE") or str(Path(app.instance_path) / "accounts.sqlite3"),
        SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    app.teardown_appcontext(close_db)
    with app.app_context():
        initialize_db()

    app.before_request(load_account)
    CSRFProtect(app)
    app.after_request(prevent_page_caching)
    app.register_error_handler(CSRFError, csrf_error)
    app.cli.add_command(create_admin)

    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/create_user", view_func=create_user, methods=["GET", "POST"])
    app.add_url_rule("/login", view_func=login, methods=["GET", "POST"])
    app.add_url_rule("/admin_login", view_func=admin_login, methods=["GET", "POST"])
    app.add_url_rule("/user", view_func=user)
    app.add_url_rule("/admin", view_func=admin)
    app.add_url_rule("/admin/reset_password", view_func=reset_password, methods=["GET", "POST"])
    app.add_url_rule("/logout", view_func=logout, methods=["POST"])
    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def initialize_db():
    database = Path(current_app.config["DATABASE"]).resolve()
    current_app.config["DATABASE"] = str(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
            session_version INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS app_settings (
            name TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
    """)
    if not current_app.secret_key:
        with db:
            db.execute(
                "INSERT INTO app_settings (name, value) VALUES ('secret_key', ?) "
                "ON CONFLICT(name) DO NOTHING",
                (secrets.token_hex(32),),
            )
            current_app.secret_key = db.execute(
                "SELECT value FROM app_settings WHERE name = 'secret_key'"
            ).fetchone()["value"]


def load_account():
    g.account = None
    account_id = session.get("account_id")
    if account_id is not None:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (account_id, session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


def prevent_page_caching(response):
    if request.endpoint != "static":
        response.cache_control.no_store = True
    return response


def role_required(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.account is None:
                return redirect(url_for(login_endpoint))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorate


def username_error(username):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username):
        return "Use 1–64 letters, numbers, dots, underscores or hyphens for the username."


def password_error(password):
    if not 8 <= len(password) <= 128:
        return "Use 8–128 characters for the password."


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


@click.command("create-admin")
@click.argument("username")
@with_appcontext
def create_admin(username):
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
    click.echo(f"Admin account {username} created.")


def index():
    return render_template("index.html")


def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = username_error(username) or password_error(password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        if not insert_account(username, password, "user"):
            error = "That username is already in use."
            return render_template("create_user.html", error=error, username=username), 409
        flash("Account created. You can now log in.")
        return redirect(url_for("login"))
    return render_template("create_user.html")


def sign_in(template, role, home_endpoint):
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, password_hash, session_version FROM accounts WHERE username = ? AND role = ?",
            (username, role),
        ).fetchone()
        if account and len(password) <= 128 and check_password_hash(account["password_hash"], password):
            session.clear()
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(home_endpoint))
        error = "Wrong username or password."
        return render_template(template, error=error, username=username), 401
    return render_template(template)


def login():
    return sign_in("login.html", "user", "user")


def admin_login():
    return sign_in("admin_login.html", "admin", "admin")


@role_required("user", "login")
def user():
    return render_template("user.html")


@role_required("admin", "admin_login")
def admin():
    return render_template("admin.html")


@role_required("admin", "admin_login")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = username_error(username) or password_error(password)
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
            return render_template("admin_reset.html", error="User account not found.", username=username), 404
        flash(f"Password reset for {username}.")
        return redirect(url_for("reset_password"))
    return render_template("admin_reset.html")


def logout():
    session.clear()
    return redirect(url_for("index"))


def csrf_error(error):
    return render_template("csrf_error.html"), 400


app = create_app()

if __name__ == "__main__":
    app.run()

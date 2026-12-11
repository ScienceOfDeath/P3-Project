import hmac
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
from werkzeug.security import check_password_hash, generate_password_hash


MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
USERNAME_ERROR = "Use 1 to 64 letters, numbers, periods, underscores, or hyphens."
PASSWORD_ERROR = f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def initialize_db(secret_key):
    db = get_db()
    with db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                session_version INTEGER NOT NULL DEFAULT 0
            )
        """)
        if secret_key:
            return secret_key

        db.execute("""
            CREATE TABLE IF NOT EXISTS app_settings (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        db.execute(
            """INSERT INTO app_settings (name, value) VALUES ('secret_key', ?)
               ON CONFLICT (name) DO NOTHING""",
            (secrets.token_hex(32),),
        )
        return db.execute(
            "SELECT value FROM app_settings WHERE name = 'secret_key'"
        ).fetchone()["value"]


def add_account(username, password, role):
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            """INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
               ON CONFLICT (username) DO NOTHING""",
            (username, password_hash, role),
        )
    return result.rowcount == 1


def role_required(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                login_page = "admin_login" if role == "admin" else "login"
                return redirect(url_for(login_page))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return protected_view
    return decorate


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def create_app(instance_path=None):
    app = Flask(__name__, instance_path=instance_path or os.environ.get("APP_INSTANCE_PATH"))
    app.config.update(
        MAX_CONTENT_LENGTH=16 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
    )

    instance = Path(app.instance_path)
    instance.mkdir(parents=True, exist_ok=True)
    app.config["DATABASE"] = instance / "accounts.sqlite3"
    app.teardown_appcontext(close_db)
    with app.app_context():
        app.secret_key = initialize_db(os.environ.get("APP_SECRET_KEY"))

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["password_min"] = MIN_PASSWORD_LENGTH
    app.jinja_env.globals["password_max"] = MAX_PASSWORD_LENGTH

    @app.before_request
    def load_account():
        g.account = None
        if "account_id" in session:
            g.account = get_db().execute(
                """SELECT id, username, role FROM accounts
                   WHERE id = ? AND session_version = ?""",
                (session["account_id"], session.get("session_version")),
            ).fetchone()
            if g.account is None:
                session.clear()

        if request.method == "POST":
            expected = session.get("csrf_token", "")
            submitted = request.form.get("csrf_token", "")
            if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
                abort(400, description="The form has expired. Reload the page and try again.")

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin(username, password):
        username = username.strip()
        if not USERNAME_PATTERN.fullmatch(username):
            raise click.ClickException(USERNAME_ERROR)
        if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
            raise click.ClickException(PASSWORD_ERROR)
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
        if not USERNAME_PATTERN.fullmatch(username):
            return render_template("create_user.html", error=USERNAME_ERROR), 400
        if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
            return render_template("create_user.html", error=PASSWORD_ERROR, username=username), 400
        if not add_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already in use.", username=username
            ), 409
        flash("Account created. You can now sign in.")
        return redirect(url_for("login"), code=303)

    def sign_in(role, template, destination):
        if request.method == "GET":
            return render_template(template)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            """SELECT id, password_hash, session_version FROM accounts
               WHERE username = ? AND role = ?""",
            (username, role),
        ).fetchone()
        if (account is None or len(password) > MAX_PASSWORD_LENGTH
                or not check_password_hash(account["password_hash"], password)):
            return render_template(template, error="Invalid username or password.", username=username), 401

        session.clear()
        session["account_id"] = account["id"]
        session["session_version"] = account["session_version"]
        return redirect(url_for(destination), code=303)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin")

    @app.get("/user")
    @role_required("user")
    def user():
        return render_template("user.html")

    @app.get("/admin")
    @role_required("admin")
    def admin():
        return render_template("admin.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @role_required("admin")
    def reset_password():
        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not USERNAME_PATTERN.fullmatch(username):
            return render_template("admin_reset.html", error=USERNAME_ERROR), 400
        if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
            return render_template("admin_reset.html", error=PASSWORD_ERROR, username=username), 400

        password_hash = generate_password_hash(password)
        db = get_db()
        with db:
            result = db.execute(
                """UPDATE accounts SET password_hash = ?, session_version = session_version + 1
                   WHERE username = ? AND role = 'user'""",
                (password_hash, username),
            )
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", error="No user account found for that username.", username=username
            ), 404
        flash(f"Password reset for {username}. Existing sessions were signed out.")
        return redirect(url_for("reset_password"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def show_error(error):
        return render_template("error.html", error=error), error.code

    return app


if __name__ == "__main__":
    create_app().run()

import os
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(Path(current_app.instance_path) / "accounts.sqlite3")
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def initialize_db(app):
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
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
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        with db:
            db.execute(
                "INSERT INTO settings (name, value) VALUES ('secret_key', ?) "
                "ON CONFLICT(name) DO NOTHING",
                (secrets.token_hex(32),),
            )
        app.secret_key = db.execute(
            "SELECT value FROM settings WHERE name = 'secret_key'"
        ).fetchone()["value"]


def username_error(username):
    if not 1 <= len(username) <= 64 or not username.isprintable():
        return "Enter a username of 1 to 64 printable characters."
    return None


def password_error(password):
    if not 8 <= len(password) <= 128:
        return "Enter a password of 8 to 128 characters."
    return None


def insert_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        result = db.execute(
            "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT(username) DO NOTHING",
            (username, password_hash, role),
        )
    return result.rowcount == 1


def load_account():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


def login_required(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None or g.account["role"] != role:
                login_page = "admin_login" if role == "admin" else "login"
                return redirect(url_for(login_page))
            return view(*args, **kwargs)

        return protected_view

    return decorate


def login_for(role, template):
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username_error(username) and 1 <= len(password) <= 128:
            account = get_db().execute(
                "SELECT id, password_hash, session_version FROM accounts "
                "WHERE username = ? AND role = ?",
                (username, role),
            ).fetchone()
            if account is not None and check_password_hash(account["password_hash"], password):
                session.clear()
                session["account_id"] = account["id"]
                session["session_version"] = account["session_version"]
                return redirect(url_for(role), code=303)

        return render_template(
            template, error="Wrong username or password.", submitted_username=username
        ), 401

    return render_template(template)


def create_app():
    instance_path = os.environ.get("APP_INSTANCE_PATH")
    app = Flask(__name__, instance_path=instance_path)
    app.config.update(
        MAX_CONTENT_LENGTH=16 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
    )
    app.teardown_appcontext(close_db)
    initialize_db(app)
    app.before_request(load_account)
    CSRFProtect(app)

    @app.errorhandler(CSRFError)
    def csrf_error(_error):
        return render_template("csrf_error.html"), 400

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

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            error = username_error(username) or password_error(password)
            if error:
                return render_template(
                    "create_user.html", error=error, submitted_username=username
                ), 400
            if not insert_account(username, password, "user"):
                return render_template(
                    "create_user.html",
                    error="That username is already in use.",
                    submitted_username=username,
                ), 409
            flash("Account created. You can now log in.")
            return redirect(url_for("login"), code=303)
        return render_template("create_user.html")

    @app.get("/user")
    @login_required("user")
    def user():
        return render_template("user.html", username=g.account["username"])

    @app.get("/admin")
    @login_required("admin")
    def admin():
        return render_template("admin.html", username=g.account["username"])

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return login_for("user", "login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return login_for("admin", "admin_login.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @login_required("admin")
    def reset_password():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            error = username_error(username) or password_error(password)
            if error:
                return render_template(
                    "admin_reset.html", error=error, submitted_username=username
                ), 400

            db = get_db()
            password_hash = generate_password_hash(password)
            with db:
                result = db.execute(
                    "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 "
                    "WHERE username = ? AND role = 'user'",
                    (password_hash, username),
                )
            if result.rowcount == 0:
                return render_template(
                    "admin_reset.html",
                    error="No user account has that username.",
                    submitted_username=username,
                ), 404

            flash(f"Password reset for {username}.")
            return redirect(url_for("reset_password"), code=303)
        return render_template("admin_reset.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    return app


app = create_app()


if __name__ == "__main__":
    app.run()

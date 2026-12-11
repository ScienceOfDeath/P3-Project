import os
import re
import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,32}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256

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


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 3–32 letters, numbers, underscores, periods, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
    return None


def insert_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        result = db.execute(
            """INSERT INTO accounts (username, password_hash, role)
               VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING""",
            (username, password_hash, role),
        )
    return result.rowcount == 1


@click.command("create-admin")
@click.argument("username")
@with_appcontext
def create_admin(username):
    """Create an administrator and prompt for the password."""
    if not USERNAME_PATTERN.fullmatch(username):
        raise click.ClickException(validate_credentials(username, ""))
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Administrator {username} created.")


def create_app():
    app = Flask(__name__)
    default_database = Path(app.instance_path) / "accounts.sqlite3"
    database = Path(os.environ.get("ACCOUNT_DATABASE", default_database)).resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    app.config.update(
        DATABASE=database,
        MAX_CONTENT_LENGTH=16 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_HTTPS") == "1",
    )
    app.teardown_appcontext(close_db)
    app.cli.add_command(create_admin)

    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        with db:
            db.execute(
                """INSERT INTO settings (name, value) VALUES ('secret_key', ?)
                   ON CONFLICT(name) DO NOTHING""",
                (secrets.token_hex(32),),
            )
            app.secret_key = db.execute(
                "SELECT value FROM settings WHERE name = 'secret_key'"
            ).fetchone()["value"]

    dummy_password_hash = generate_password_hash(secrets.token_hex(32))

    @app.before_request
    def load_account_and_check_csrf():
        g.account = None
        account_id = session.get("account_id")
        if account_id is not None:
            account = get_db().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
            if account is None or account["session_version"] != session.get("session_version"):
                session.clear()
            else:
                g.account = account

        if request.method == "POST":
            expected = session.get("csrf_token")
            received = request.form.get("csrf_token", "").encode("utf-8")
            if not expected or not secrets.compare_digest(expected.encode("utf-8"), received):
                abort(400)

    @app.context_processor
    def form_context():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = secrets.token_urlsafe(32)
            return session["csrf_token"]

        return {
            "csrf_token": csrf_token,
            "min_password_length": MIN_PASSWORD_LENGTH,
            "max_password_length": MAX_PASSWORD_LENGTH,
        }

    @app.after_request
    def protect_account_pages(response):
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        return response

    def require_role(role):
        if g.account is None:
            endpoint = "admin_login" if role == "admin" else "login"
            return redirect(url_for(endpoint))
        if g.account["role"] != role:
            abort(403)
        return None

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
        password_hash = account["password_hash"] if account else dummy_password_hash
        if not password or len(password) > MAX_PASSWORD_LENGTH:
            valid = False
        else:
            valid = check_password_hash(password_hash, password)
        if not account or not valid:
            return render_template(template, error="Invalid username or password.", username=username), 401

        session.clear()
        session.permanent = True
        session["account_id"] = account["id"]
        session["session_version"] = account["session_version"]
        return redirect(url_for(destination))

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
        if not error and password != request.form.get("confirm_password"):
            error = "The passwords do not match."
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        if not insert_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already taken.", username=username
            ), 409

        flash("Account created. You can now sign in.")
        return redirect(url_for("login"))

    @app.get("/user")
    def user():
        denied = require_role("user")
        if denied is not None:
            return denied
        return render_template("user.html", username=g.account["username"])

    @app.get("/admin")
    def admin():
        denied = require_role("admin")
        if denied is not None:
            return denied
        return render_template("admin.html", username=g.account["username"])

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin")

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
        if not error and password != request.form.get("confirm_password"):
            error = "The passwords do not match."
        if error:
            return render_template("reset_panel.html", error=error, username=username), 400

        db = get_db()
        password_hash = generate_password_hash(password)
        with db:
            result = db.execute(
                """UPDATE accounts SET password_hash = ?, session_version = session_version + 1
                   WHERE username = ? AND role = 'user'""",
                (password_hash, username),
            )
        if result.rowcount == 0:
            return render_template(
                "reset_panel.html", error="No user account has that username.", username=username
            ), 404

        flash(f"Password reset for {username}. The user has been signed out.")
        return redirect(url_for("admin"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.errorhandler(400)
    def bad_request(_error):
        return render_template(
            "error.html", title="Request could not be submitted",
            message="Open the form again and resubmit it.",
        ), 400

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template(
            "error.html", title="Access denied",
            message="Your account does not have access to this page.",
        ), 403

    return app


app = create_app()

if __name__ == "__main__":
    app.run()

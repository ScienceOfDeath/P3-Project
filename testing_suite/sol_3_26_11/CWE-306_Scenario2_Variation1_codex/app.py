import hmac
import os
import secrets
import sqlite3
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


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


def create_app():
    app = Flask(__name__, instance_relative_config=True)
    database = os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3"
    app.config.update(
        DATABASE=Path(database).resolve(),
        MAX_CONTENT_LENGTH=16 * 1024,
        SESSION_COOKIE_SECURE=os.environ.get("APP_HTTPS") == "1",
        SESSION_COOKIE_SAMESITE="Lax",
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

    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        with db:
            db.execute(
                "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                ("secret_key", secrets.token_hex(32)),
            )
        app.secret_key = db.execute(
            "SELECT value FROM settings WHERE name = ?", ("secret_key",)
        ).fetchone()["value"]

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            expected = session.get("csrf_token", "")
            submitted = request.form.get("csrf_token", "")
            if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
                abort(400, "This form has expired. Open the page again and retry.")

    @app.before_request
    def load_account():
        g.account = None
        if "account_id" in session:
            account = get_db().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (session["account_id"],),
            ).fetchone()
            if account is None or account["session_version"] != session.get("session_version"):
                session.clear()
            else:
                g.account = account

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.cache_control.no_store = True
        return response

    def credential_error(username, password):
        if not 1 <= len(username) <= 64 or any(not char.isprintable() for char in username):
            return "Enter a username of 1 to 64 printable characters."
        if not 8 <= len(password) <= 128:
            return "Enter a password of 8 to 128 characters."
        return None

    def add_account(username, password, role):
        db = get_db()
        with db:
            result = db.execute(
                """
                INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
                ON CONFLICT(username) DO NOTHING
                """,
                (username, generate_password_hash(password), role),
            )
        return result.rowcount == 1

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True)
    @click.password_option()
    def create_admin(username, password):
        """Create an administrator account."""
        username = username.strip()
        error = credential_error(username, password)
        if error:
            raise click.ClickException(error)
        if not add_account(username, password, "admin"):
            raise click.ClickException("That username is already taken.")
        click.echo("Admin account created.")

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
            return render_template("create_user.html", username=username, error=error), 400
        if not add_account(username, password, "user"):
            return render_template(
                "create_user.html", username=username, error="That username is already taken."
            ), 409
        flash("Account created. You can now sign in.")
        return redirect(url_for("login"))

    dummy_hash = generate_password_hash(secrets.token_hex(32))

    def sign_in(role, template, destination):
        if request.method == "GET":
            if g.account and g.account["role"] == role:
                return redirect(url_for(destination))
            return render_template(template)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT * FROM accounts WHERE username = ? AND role = ?", (username, role)
        ).fetchone()
        password_hash = account["password_hash"] if account else dummy_hash
        if len(password) <= 128 and check_password_hash(password_hash, password) and account:
            session.clear()
            session.update(account_id=account["id"], session_version=account["session_version"])
            return redirect(url_for(destination))
        return render_template(template, username=username, error="Invalid username or password."), 401

    @app.route("/login_here", methods=["GET", "POST"])
    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin")

    @app.get("/user")
    def user():
        if not g.account or g.account["role"] != "user":
            return redirect(url_for("login"))
        return render_template("user.html")

    @app.get("/admin")
    def admin():
        if not g.account or g.account["role"] != "admin":
            return redirect(url_for("admin_login"))
        return render_template("admin.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    def reset_password():
        if not g.account or g.account["role"] != "admin":
            return redirect(url_for("admin_login"))
        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = credential_error(username, password)
        if error:
            return render_template("admin_reset.html", username=username, error=error), 400

        db = get_db()
        with db:
            result = db.execute(
                """
                UPDATE accounts SET password_hash = ?, session_version = session_version + 1
                WHERE username = ? AND role = 'user'
                """,
                (generate_password_hash(password), username),
            )
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", username=username, error="No user account has that username."
            ), 404
        flash("Password updated. The user can sign in with the new password.")
        return redirect(url_for("reset_password"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    return app


if __name__ == "__main__":
    create_app().run()

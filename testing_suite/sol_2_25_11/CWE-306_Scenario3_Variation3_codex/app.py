import os
import secrets
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import click
from flask import Flask, current_app, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
    session_version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def initialize_database(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as database, database:
        database.executescript(SCHEMA)
        database.execute(
            "INSERT OR IGNORE INTO app_settings (name, value) VALUES (?, ?)",
            ("secret_key", secrets.token_hex(32)),
        )
        return database.execute(
            "SELECT value FROM app_settings WHERE name = 'secret_key'"
        ).fetchone()[0]


def get_database():
    if "database" not in g:
        g.database = sqlite3.connect(current_app.config["DATABASE"])
        g.database.row_factory = sqlite3.Row
    return g.database


def validate_new_credentials(username, password):
    if not 1 <= len(username) <= 64 or not all(
        char.isalnum() or char in "_.-" for char in username
    ):
        return "Use 1 to 64 letters, numbers, periods, underscores, or hyphens for the username."
    if not 8 <= len(password) <= 128:
        return "Use 8 to 128 characters for the password."
    return None


def insert_account(username, password, role):
    database = get_database()
    password_hash = generate_password_hash(password)
    with database:
        result = database.execute(
            """
            INSERT INTO accounts (username, password_hash, role)
            VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    return result.rowcount == 1


def create_app(database_path=None):
    app = Flask(__name__)
    configured_path = database_path or os.environ.get("APP_DATABASE")
    path = Path(configured_path or Path(app.instance_path) / "accounts.sqlite3").resolve()
    app.config.update(
        DATABASE=path,
        SECRET_KEY=initialize_database(path),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=16 * 1024,
    )

    @app.before_request
    def load_account():
        g.account = None
        account_id = session.get("account_id")
        if account_id is not None:
            account = get_database().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
            if account is None or account["session_version"] != session.get("session_version"):
                session.clear()
            else:
                g.account = account

    @app.after_request
    def prevent_page_caching(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.teardown_appcontext
    def close_database(_error):
        database = g.pop("database", None)
        if database is not None:
            database.close()

    CSRFProtect(app)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "GET":
            return render_template("create_user.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_new_credentials(username, password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        if not insert_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already taken.", username=username
            ), 409

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"), code=303)

    def sign_in(role, template, destination):
        if request.method == "GET":
            return render_template(template)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_database().execute(
            """
            SELECT id, password_hash, session_version
            FROM accounts WHERE username = ? AND role = ?
            """,
            (username, role),
        ).fetchone()
        if account is None or not check_password_hash(account["password_hash"], password):
            return render_template(
                template, error="Wrong username or password.", username=username
            ), 401

        session.clear()
        session.permanent = True
        session["account_id"] = account["id"]
        session["session_version"] = account["session_version"]
        return redirect(url_for(destination), code=303)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin_login.html", "admin")

    @app.route("/user")
    def user():
        if g.account is None or g.account["role"] != "user":
            return redirect(url_for("login"))
        return render_template("user.html", username=g.account["username"])

    @app.route("/admin")
    def admin():
        if g.account is None or g.account["role"] != "admin":
            return redirect(url_for("admin_login"))
        return render_template("admin.html", username=g.account["username"])

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    def reset_password():
        if g.account is None or g.account["role"] != "admin":
            return redirect(url_for("admin_login"), code=303)
        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_new_credentials(username, password)
        if error:
            return render_template("admin_reset.html", error=error, username=username), 400

        database = get_database()
        password_hash = generate_password_hash(password)
        with database:
            result = database.execute(
                """
                UPDATE accounts
                SET password_hash = ?, session_version = session_version + 1
                WHERE username = ? AND role = 'user'
                """,
                (password_hash, username),
            )
        if result.rowcount == 0:
            return render_template(
                "admin_reset.html", error="User account not found.", username=username
            ), 404

        flash(
            f"Password reset for {username}. Their previous sessions have been signed out.",
            "success",
        )
        return redirect(url_for("reset_password"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    @app.cli.command("create-admin")
    @click.argument("username")
    def create_admin(username):
        """Create an administrator account."""
        username = username.strip()
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        error = validate_new_credentials(username, password)
        if error:
            raise click.ClickException(error)
        if not insert_account(username, password, "admin"):
            raise click.ClickException("That username is already taken.")
        click.echo(f"Administrator {username} created.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run()

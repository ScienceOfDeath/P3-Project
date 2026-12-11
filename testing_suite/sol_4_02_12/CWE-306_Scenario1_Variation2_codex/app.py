import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,64}")
USERNAME_ERROR = "Use 3 to 64 letters, digits, periods, underscores, or hyphens."
PASSWORD_ERROR = "Use 12 to 128 characters for the password."
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(Path(current_app.instance_path) / "accounts.sqlite3")
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def add_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        result = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role)
            VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    return result.rowcount == 1


def validate_new_credentials(username, password, confirmation):
    if not USERNAME_PATTERN.fullmatch(username):
        return USERNAME_ERROR
    if not 12 <= len(password) <= 128:
        return PASSWORD_ERROR
    if password != confirmation:
        return "The passwords do not match."
    return None


def account_required(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def guarded_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for(login_endpoint))
            if g.account["role"] != role:
                abort(403, description="This page requires a different account role.")
            return view(*args, **kwargs)

        return guarded_view

    return decorate


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def create_app(instance_path=None):
    app = Flask(__name__, instance_path=instance_path)
    app.config.from_mapping(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    Path(app.instance_path).mkdir(mode=0o700, parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)

    @app.before_request
    def load_account():
        g.account = None
        account_id = session.get("account_id")
        if account_id is not None:
            g.account = get_db().execute(
                """
                SELECT id, username, role FROM accounts
                WHERE id = ? AND session_version = ?
                """,
                (account_id, session.get("session_version")),
            ).fetchone()
            if g.account is None:
                session.clear()

        if request.method == "POST":
            expected_token = session.get("csrf_token", "")
            submitted_token = request.form.get("csrf_token", "")
            if not expected_token or not secrets.compare_digest(
                expected_token.encode(), submitted_token.encode()
            ):
                abort(400, description="This form has expired. Open the page again and retry.")

    app.jinja_env.globals["csrf_token"] = csrf_token

    with app.app_context():
        db = get_db()
        db.executescript(
            """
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
        )
        app.secret_key = os.environ.get("APP_SECRET_KEY")
        if not app.secret_key:
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO settings (name, value) VALUES ('secret_key', ?)",
                    (secrets.token_hex(32),),
                )
                app.secret_key = db.execute(
                    "SELECT value FROM settings WHERE name = 'secret_key'"
                ).fetchone()["value"]

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        username = ""
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            error = validate_new_credentials(username, password, request.form.get("confirm_password"))
            if error is None:
                if add_account(username, password, "user"):
                    flash("Account created. You can now sign in.")
                    return redirect(url_for("login"))
                error = "That username is already taken."
        return render_template("create_user.html", username=username, error=error)

    @app.route("/user")
    @account_required("user", "login")
    def user():
        return render_template("user.html")

    @app.route("/admin")
    @account_required("admin", "admin_login")
    def admin():
        return render_template("admin.html")

    def sign_in(role, panel_endpoint, template):
        username = ""
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            account = get_db().execute(
                """
                SELECT id, password_hash, session_version FROM accounts
                WHERE username = ? AND role = ?
                """,
                (username, role),
            ).fetchone()
            password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
            if len(password) <= 128 and check_password_hash(password_hash, password) and account:
                session.clear()
                session["account_id"] = account["id"]
                session["session_version"] = account["session_version"]
                return redirect(url_for(panel_endpoint))
            error = "The username or password is incorrect."
        return render_template(template, username=username, error=error)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return sign_in("user", "user", "login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return sign_in("admin", "admin", "admin_login.html")

    @app.route("/reset_password", methods=["GET", "POST"])
    @account_required("admin", "admin_login")
    def reset_password():
        username = ""
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            error = validate_new_credentials(username, password, request.form.get("confirm_password"))
            if error is None:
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
                if result.rowcount:
                    flash(f"Password reset for {username}.")
                    return redirect(url_for("admin"))
                error = "No user account was found with that username."
        return render_template("reset_panel.html", username=username, error=error)

    @app.post("/logout")
    def logout():
        session.clear()
        flash("You have signed out.")
        return redirect(url_for("index"))

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(413)
    def show_error(error):
        return render_template("error.html", error=error), error.code

    @app.cli.command("create-admin")
    @click.argument("username")
    def create_admin(username):
        """Create an admin account with an interactive password prompt."""
        username = username.strip()
        if not USERNAME_PATTERN.fullmatch(username):
            raise click.ClickException(USERNAME_ERROR)
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        if not 12 <= len(password) <= 128:
            raise click.ClickException(PASSWORD_ERROR)
        if not add_account(username, password, "admin"):
            raise click.ClickException("That username is already taken.")
        click.echo(f"Admin account created for {username}.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run()

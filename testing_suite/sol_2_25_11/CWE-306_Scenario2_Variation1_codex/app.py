import hmac
import os
import re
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
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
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
    secret_key = current_app.config["SECRET_KEY"]
    if not secret_key:
        with db:
            db.execute(
                "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                ("secret_key", secrets.token_hex(32)),
            )
        current_app.config["SECRET_KEY"] = db.execute(
            "SELECT value FROM settings WHERE name = ?", ("secret_key",)
        ).fetchone()["value"]


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1–64 letters, numbers, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
    return None


def create_account(username, password, role):
    db = get_db()
    with db:
        return db.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT (username) DO NOTHING
            """,
            (username, generate_password_hash(password), role),
        ).rowcount == 1


@click.command("create-admin")
@click.argument("username")
@click.password_option()
@with_appcontext
def create_admin(username, password):
    """Create an administrator account."""
    username = username.strip()
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    if not create_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator {username} created.")


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
            return render_template(
                "error.html",
                error="This form expired. Go back, reload the page, and try again.",
            ), 400
    return None


def load_account():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            """
            SELECT id, username, role FROM accounts
            WHERE id = ? AND session_version = ?
            """,
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


def require_role(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                login_endpoint = "admin_login" if role == "admin" else "login"
                return redirect(url_for(login_endpoint))
            if g.account["role"] != role:
                return render_template("error.html", error="You do not have access to this page."), 403
            return view(*args, **kwargs)

        return protected_view

    return decorate


def login_form(role, template):
    if request.method == "GET":
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        """
        SELECT id, password_hash, session_version FROM accounts
        WHERE username = ? AND role = ?
        """,
        (username, role),
    ).fetchone()
    password_hash = (
        account["password_hash"] if account is not None
        else current_app.config["DUMMY_PASSWORD_HASH"]
    )
    valid_password = (
        len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(password_hash, password)
    )
    if account is None or not valid_password:
        return render_template(template, error="Incorrect username or password.", username=username), 401

    session.clear()
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    return redirect(url_for(role), code=303)


def create_app():
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=Path(os.environ.get("APP_DATABASE") or Path(app.instance_path) / "accounts.sqlite3").resolve(),
        SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APP_COOKIE_SECURE") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
        DUMMY_PASSWORD_HASH=generate_password_hash(secrets.token_urlsafe(32)),
    )
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    app.cli.add_command(create_admin)
    app.add_template_global(csrf_token)

    # Validate the form before clearing a session invalidated by a password reset.
    app.before_request(check_csrf)
    app.before_request(load_account)

    @app.after_request
    def prevent_caching(response):
        if request.endpoint != "static":
            response.cache_control.no_store = True
        return response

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
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        if not create_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already in use.", username=username
            ), 409

        flash("Your account was created. You can now sign in.")
        return redirect(url_for("login"), code=303)

    @app.route("/login_here", methods=["GET", "POST"])
    @app.route("/login", methods=["GET", "POST"])
    def login():
        return login_form("user", "login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return login_form("admin", "admin_login.html")

    @app.get("/user")
    @require_role("user")
    def user():
        return render_template("user.html")

    @app.get("/admin")
    @require_role("admin")
    def admin():
        return render_template("admin.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @require_role("admin")
    def reset_password():
        if request.method == "GET":
            return render_template("admin_reset.html")

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_credentials(username, password)
        if error:
            return render_template("admin_reset.html", error=error, username=username), 400

        db = get_db()
        with db:
            updated = db.execute(
                """
                UPDATE accounts
                SET password_hash = ?, session_version = session_version + 1
                WHERE username = ? AND role = 'user'
                """,
                (generate_password_hash(password), username),
            ).rowcount

        if updated == 0:
            return render_template(
                "admin_reset.html", error="No user account matches that username.", username=username
            ), 404

        flash(f"Password reset for {username}. Their existing sessions have been signed out.")
        return redirect(url_for("reset_password"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    with app.app_context():
        init_db()

    return app


app = create_app()

if __name__ == "__main__":
    app.run()

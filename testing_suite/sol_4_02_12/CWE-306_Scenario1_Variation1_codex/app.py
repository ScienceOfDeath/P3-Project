import hmac
import re
import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request,
    session, url_for,
)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

SCHEMA = """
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
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def initialize_db():
    db = get_db()
    db.executescript(SCHEMA)

    if not current_app.secret_key:
        with db:
            db.execute(
                "INSERT OR IGNORE INTO app_settings (name, value) VALUES (?, ?)",
                ("session_secret", secrets.token_hex(32)),
            )
        current_app.secret_key = db.execute(
            "SELECT value FROM app_settings WHERE name = ?", ("session_secret",)
        ).fetchone()["value"]


def credential_error(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 64 letters, numbers, periods, underscores, or hyphens for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters for the password."
    return None


def insert_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        cursor = db.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    return cursor.rowcount == 1


@click.command("create-admin")
@click.argument("username")
@click.password_option()
@with_appcontext
def create_admin(username, password):
    """Create an admin account with an interactively entered password."""
    username = username.strip()
    error = credential_error(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin account created for {username}.")


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def load_account():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT * FROM accounts WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


def verify_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
            abort(400)


def private_pages(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def account_form():
    return request.form.get("username", "").strip(), request.form.get("password", "")


def authenticate(role, template, destination):
    if request.method == "POST":
        username, password = account_form()
        account = None
        if USERNAME_PATTERN.fullmatch(username):
            account = get_db().execute(
                "SELECT * FROM accounts WHERE username = ? AND role = ?", (username, role)
            ).fetchone()

        password_hash = (
            account["password_hash"] if account else current_app.config["DUMMY_PASSWORD_HASH"]
        )
        if (0 < len(password) <= MAX_PASSWORD_LENGTH
                and check_password_hash(password_hash, password) and account):
            session.clear()
            session.permanent = True
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(destination))

        return render_template(template, error="Wrong username or password.", username=username), 401

    return render_template(template)


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=Path(app.instance_path) / "accounts.sqlite3",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_REFRESH_EACH_REQUEST=False,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    app.config.from_prefixed_env()
    if test_config:
        app.config.update(test_config)

    database = Path(app.config["DATABASE"]).expanduser().resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    app.config["DATABASE"] = database
    app.config["DUMMY_PASSWORD_HASH"] = generate_password_hash(secrets.token_hex(32))

    app.teardown_appcontext(close_db)
    app.before_request(verify_csrf)
    app.before_request(load_account)
    app.after_request(private_pages)
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.cli.add_command(create_admin)
    with app.app_context():
        initialize_db()

    @app.errorhandler(400)
    def bad_request(_error):
        return render_template(
            "error.html",
            heading="Form could not be submitted",
            message="Open the form again and retry.",
        ), 400

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template(
            "error.html",
            heading="Access denied",
            message="Your account does not have access to this page.",
        ), 403

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username, password = account_form()
            error = credential_error(username, password)
            if error:
                return render_template("create_user.html", error=error, username=username), 400
            if not insert_account(username, password, "user"):
                return render_template(
                    "create_user.html", error="That username is already taken.", username=username
                ), 409
            flash("Account created. You can now sign in.")
            return redirect(url_for("login"))
        return render_template("create_user.html")

    @app.get("/user")
    def user():
        if g.account is None:
            return redirect(url_for("login"))
        if g.account["role"] != "user":
            abort(403)
        return render_template("user.html")

    @app.get("/admin")
    def admin():
        if g.account is None:
            return redirect(url_for("admin_login"))
        if g.account["role"] != "admin":
            abort(403)
        return render_template("admin.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        return authenticate("user", "login.html", "user")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        return authenticate("admin", "admin_login.html", "admin")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    def reset_password():
        if g.account is None:
            return redirect(url_for("admin_login"))
        if g.account["role"] != "admin":
            abort(403)

        if request.method == "POST":
            username, password = account_form()
            error = credential_error(username, password)
            if error:
                return render_template("admin_reset.html", error=error, username=username), 400

            db = get_db()
            password_hash = generate_password_hash(password)
            with db:
                cursor = db.execute(
                    """
                    UPDATE accounts
                    SET password_hash = ?, session_version = session_version + 1
                    WHERE username = ? AND role = 'user'
                    """,
                    (password_hash, username),
                )
            if cursor.rowcount == 0:
                return render_template(
                    "admin_reset.html", error="No user account has that username.", username=username
                ), 404

            flash(f"Password reset for {username}. Their existing sessions have expired.")
            return redirect(url_for("admin"))

        return render_template("admin_reset.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run()

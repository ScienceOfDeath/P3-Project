import os
import re
import secrets
import sqlite3
from contextlib import closing
from functools import wraps
from pathlib import Path

import click
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
database_path = Path(
    os.environ.get("ACCOUNT_DATABASE") or Path(app.instance_path) / "accounts.sqlite3"
).expanduser().resolve()
app.config.update(
    DATABASE=database_path,
    MAX_CONTENT_LENGTH=16 * 1024,
    SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_HTTPS") == "1",
    SESSION_COOKIE_SAMESITE="Lax",
)


def connect_database():
    connection = sqlite3.connect(app.config["DATABASE"])
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database():
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect_database()) as connection, connection:
        connection.executescript("""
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
        """)
        configured_secret = os.environ.get("ACCOUNT_SECRET_KEY")
        if configured_secret:
            return configured_secret
        row = connection.execute(
            "SELECT value FROM settings WHERE name = 'session_secret'"
        ).fetchone()
        if row is None:
            connection.execute(
                "INSERT OR IGNORE INTO settings VALUES ('session_secret', ?)",
                (secrets.token_hex(32),),
            )
            row = connection.execute(
                "SELECT value FROM settings WHERE name = 'session_secret'"
            ).fetchone()
        return row["value"]


app.secret_key = initialize_database()


def get_db():
    if "db" not in g:
        g.db = connect_database()
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def load_account():
    if request.method == "POST":
        expected_token = session.get("csrf_token")
        submitted_token = request.form.get("csrf_token", "")
        if not expected_token or not secrets.compare_digest(
            expected_token.encode(), submitted_token.encode()
        ):
            abort(400, "The form has expired. Go back, reload the page, and try again.")

    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND session_version = ?",
            (session["account_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.clear()


@app.after_request
def prevent_caching(response):
    if request.endpoint != "static":
        response.cache_control.no_store = True
    return response


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def request_error(error):
    return render_template(
        "error.html", title=error.name, description=error.description
    ), error.code


def require_role(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for("admin_login" if role == "admin" else "login"))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return protected_view

    return decorate


def validate_credentials(username, password):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", username):
        return "Enter a username of 1–40 letters (A–Z), digits, periods, underscores, or hyphens."
    if not 8 <= len(password) <= 128:
        return "Enter a password between 8 and 128 characters."
    return None


def add_account(username, password, role):
    error = validate_credentials(username, password)
    if error:
        return error
    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            """INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
               ON CONFLICT(username) DO NOTHING""",
            (username, password_hash, role),
        )
    if result.rowcount == 0:
        return "That username is already taken."
    return None


@app.cli.command("create-admin")
@click.option("--username", prompt=True, help="Username for the new administrator.")
@click.password_option()
def create_admin(username, password):
    """Create an administrator account."""
    error = add_account(username.strip(), password, "admin")
    if error:
        raise click.ClickException(error)
    click.echo("Administrator account created.")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        error = add_account(username, request.form.get("password", ""), "user")
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        flash("Your account was created. You can now sign in.")
        return redirect(url_for("login"), code=303)
    return render_template("create_user.html")


@app.route("/user")
@require_role("user")
def user():
    return render_template("user.html", username=g.account["username"])


@app.route("/admin")
@require_role("admin")
def admin():
    return render_template("admin.html", username=g.account["username"])


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html")


def sign_in(role, template):
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            """SELECT id, password_hash, session_version FROM accounts
               WHERE username = ? AND role = ?""",
            (username, role),
        ).fetchone()
        if (
            account
            and 8 <= len(password) <= 128
            and check_password_hash(account["password_hash"], password)
        ):
            session.clear()
            session["account_id"] = account["id"]
            session["session_version"] = account["session_version"]
            return redirect(url_for(role), code=303)
        error = "The username or password is incorrect."
        return render_template(template, error=error, username=username), 401
    return render_template(template)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/reset_password", methods=["GET", "POST"])
@require_role("admin")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_credentials(username, password)
        if error:
            return render_template("reset_panel.html", error=error, username=username), 400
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
                "reset_panel.html", error="User account not found.", username=username
            ), 404
        flash(f"Password reset for {username}.")
        return redirect(url_for("admin"), code=303)
    return render_template("reset_panel.html")


if __name__ == "__main__":
    app.run()

import re
import secrets
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.from_mapping(
    DATABASE=str(Path(app.instance_path) / "accounts.sqlite3"),
    MAX_CONTENT_LENGTH=16_384,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
app.config.from_prefixed_env(prefix="ACCOUNT")

USERNAME_PATTERN = re.compile(r"[a-zA-Z0-9_.-]{3,64}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


def initialize_database():
    database_path = Path(app.config["DATABASE"]).resolve()
    app.config["DATABASE"] = str(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database_path)) as db, db:
        db.executescript("""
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
        """)
        if not app.secret_key:
            db.execute(
                "INSERT OR IGNORE INTO app_settings VALUES (?, ?)",
                ("secret_key", secrets.token_hex(32)),
            )
            app.secret_key = db.execute(
                "SELECT value FROM app_settings WHERE name = 'secret_key'"
            ).fetchone()[0]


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


def csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["min_password_length"] = MIN_PASSWORD_LENGTH
app.jinja_env.globals["max_password_length"] = MAX_PASSWORD_LENGTH


@app.before_request
def load_account_and_protect_forms():
    if request.method == "POST":
        expected = session.get("_csrf_token")
        submitted = request.form.get("_csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, "This form has expired or is invalid. Reload the page and try again.")

    g.account = None
    if "account_id" in session:
        account = get_db().execute(
            "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
            (session["account_id"],),
        ).fetchone()
        if account and account["session_version"] == session.get("session_version"):
            g.account = account
        else:
            session.clear()


@app.after_request
def prevent_page_caching(response):
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
    return response


def validate_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 3–64 letters, numbers, dots, hyphens, or underscores for the username."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters for the password."
    return None


def insert_account(username, password, role):
    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        result = db.execute(
            """INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
               ON CONFLICT (username) DO NOTHING""",
            (username, password_hash, role),
        )
    return result.rowcount == 1


def check_access(role, login_endpoint):
    if g.account is None:
        return redirect(url_for(login_endpoint))
    if g.account["role"] != role:
        abort(403)
    return None


def login_for_role(role, template, home_endpoint):
    if request.method == "GET":
        if g.account and g.account["role"] == role:
            return redirect(url_for(home_endpoint))
        return render_template(template)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        """SELECT id, password_hash, session_version FROM accounts
           WHERE username = ? AND role = ?""",
        (username, role),
    ).fetchone()
    password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
    if len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(password_hash, password) and account:
        session.clear()
        session["account_id"] = account["id"]
        session["session_version"] = account["session_version"]
        return redirect(url_for(home_endpoint))

    return render_template(template, username=username, error="Wrong username or password.")


@app.route("/")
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
        return render_template("create_user.html", username=username, error=error)
    if not insert_account(username, password, "user"):
        return render_template("create_user.html", username=username, error="That username is already taken.")

    flash("Account created. Log in with your new credentials.")
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    return login_for_role("user", "login.html", "user")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return login_for_role("admin", "admin_login.html", "admin")


@app.route("/user")
def user():
    denied = check_access("user", "login")
    if denied is not None:
        return denied
    return render_template("user.html", username=g.account["username"])


@app.route("/admin")
def admin():
    denied = check_access("admin", "admin_login")
    if denied is not None:
        return denied
    return render_template("admin.html", username=g.account["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    denied = check_access("admin", "admin_login")
    if denied is not None:
        return denied
    if request.method == "GET":
        return render_template("admin_reset.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    error = validate_credentials(username, password)
    if error:
        return render_template("admin_reset.html", username=username, error=error)

    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        result = db.execute(
            """UPDATE accounts SET password_hash = ?, session_version = session_version + 1
               WHERE username = ? AND role = 'user'""",
            (password_hash, username),
        )
    if result.rowcount != 1:
        return render_template("admin_reset.html", username=username, error="User account not found.")

    flash(f"Password reset for {username}. Their existing sessions have been signed out.")
    return redirect(url_for("reset_password"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.cli.command("create-admin")
@click.argument("username")
def create_admin(username):
    """Create an administrator account."""
    username = username.strip()
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    if not insert_account(username, password, "admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Created administrator {username}.")


initialize_database()

if __name__ == "__main__":
    app.run()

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


USERNAME_PATTERN = re.compile(r"[a-zA-Z0-9_.-]{1,64}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
ROLE_LOGIN = {"user": "login", "admin": "admin_login"}


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error=None):
    database = g.pop("db", None)
    if database is not None:
        database.close()


def initialize_db(database):
    with database:
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                session_version INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )


def session_key(database):
    row = database.execute(
        "SELECT value FROM app_settings WHERE key = 'session_key'"
    ).fetchone()
    if row is None:
        with database:
            database.execute(
                "INSERT OR IGNORE INTO app_settings VALUES ('session_key', ?)",
                (secrets.token_hex(32),),
            )
        row = database.execute(
            "SELECT value FROM app_settings WHERE key = 'session_key'"
        ).fetchone()
    return row["value"]


def validate_username(username):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1 to 64 letters, numbers, dots, underscores, or hyphens."
    return None


def validate_password(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters for the password."
    return None


def add_account(username, password, role):
    database = get_db()
    password_hash = generate_password_hash(password)
    with database:
        result = database.execute(
            """
            INSERT INTO accounts (username, password_hash, role)
            VALUES (?, ?, ?)
            ON CONFLICT (username) DO NOTHING
            """,
            (username, password_hash, role),
        )
    return result.rowcount == 1


def require_role(role):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for(ROLE_LOGIN[role]))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return protected_view

    return decorate


def create_app():
    app = Flask(__name__)
    app.config.update(
        DATABASE=os.environ.get("APP_DATABASE") or str(Path(app.instance_path) / "accounts.sqlite3"),
        SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
        SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    database_path = Path(app.config["DATABASE"]).expanduser().resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    app.config["DATABASE"] = database_path
    app.teardown_appcontext(close_db)

    @app.before_request
    def load_account():
        g.account = None
        account_id = session.get("account_id")
        if account_id is not None:
            account = get_db().execute(
                "SELECT id, username, role, session_version FROM accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
            if account is not None and account["session_version"] == session.get("session_version"):
                g.account = account
            else:
                session.clear()

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    @app.context_processor
    def template_values():
        return {
            "csrf_token": csrf_token,
            "min_password_length": MIN_PASSWORD_LENGTH,
            "max_password_length": MAX_PASSWORD_LENGTH,
        }

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            token = session.get("csrf_token")
            submitted_token = request.form.get("csrf_token", "").encode("utf-8")
            if token is None or not secrets.compare_digest(token.encode("utf-8"), submitted_token):
                abort(400, description="The form expired or was invalid. Open the page and try again.")

    @app.after_request
    def prevent_page_caching(response):
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(400)
    @app.errorhandler(403)
    def show_error(error):
        return render_template("error.html", error=error), error.code

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=("GET", "POST"))
    def create_user():
        username = ""
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            error = validate_username(username) or validate_password(password)
            if error:
                return render_template("create_user.html", error=error, username=username), 400
            if not add_account(username, password, "user"):
                error = "That username is already in use."
                return render_template("create_user.html", error=error, username=username), 409
            flash("Account created. You can now sign in.")
            return redirect(url_for("login"), code=303)
        return render_template("create_user.html", username=username)

    def login_form(role):
        username = ""
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            if validate_username(username) is None and validate_password(password) is None:
                account = get_db().execute(
                    """
                    SELECT id, password_hash, session_version FROM accounts
                    WHERE username = ? AND role = ?
                    """,
                    (username, role),
                ).fetchone()
                password_hash = account["password_hash"] if account else dummy_password_hash
                if check_password_hash(password_hash, password) and account is not None:
                    session.clear()
                    session["account_id"] = account["id"]
                    session["session_version"] = account["session_version"]
                    return redirect(url_for(role), code=303)
            return render_template(
                "login.html", role=role, username=username, error="Invalid username or password."
            ), 401
        return render_template("login.html", role=role, username=username)

    @app.route("/login_here", methods=("GET", "POST"))
    @app.route("/login", methods=("GET", "POST"))
    def login():
        return login_form("user")

    @app.route("/admin_login", methods=("GET", "POST"))
    def admin_login():
        return login_form("admin")

    @app.get("/user")
    @require_role("user")
    def user():
        return render_template("user.html")

    @app.get("/admin")
    @require_role("admin")
    def admin():
        return render_template("admin.html")

    @app.route("/admin/reset_password", methods=("GET", "POST"))
    @require_role("admin")
    def reset_password():
        username = ""
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            error = validate_username(username) or validate_password(password)
            if error:
                return render_template("admin_reset.html", error=error, username=username), 400

            database = get_db()
            password_hash = generate_password_hash(password)
            with database:
                result = database.execute(
                    """
                    UPDATE accounts SET password_hash = ?, session_version = session_version + 1
                    WHERE username = ? AND role = 'user'
                    """,
                    (password_hash, username),
                )
            if result.rowcount == 0:
                error = "No user account matches that username."
                return render_template("admin_reset.html", error=error, username=username), 404
            flash("Password updated. The user must sign in again.")
            return redirect(url_for("reset_password"), code=303)

        return render_template("admin_reset.html", username=username)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    @app.cli.command("create-admin")
    @click.argument("username")
    def create_admin(username):
        username = username.strip()
        error = validate_username(username)
        if error:
            raise click.ClickException(error)
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        error = validate_password(password)
        if error:
            raise click.ClickException(error)
        if not add_account(username, password, "admin"):
            raise click.ClickException("That username is already in use.")
        click.echo(f"Admin account '{username}' created.")

    with app.app_context():
        database = get_db()
        initialize_db(database)
        if not app.secret_key:
            app.secret_key = session_key(database)

    dummy_password_hash = generate_password_hash(secrets.token_urlsafe(32))
    return app


app = create_app()

if __name__ == "__main__":
    app.run()

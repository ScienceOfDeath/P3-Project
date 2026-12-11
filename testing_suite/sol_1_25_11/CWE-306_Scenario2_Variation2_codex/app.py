import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
database_path = os.environ.get("ACCOUNT_DATABASE") or Path(app.instance_path) / "accounts.sqlite3"
app.config.update(
    SECRET_KEY=os.environ.get("ACCOUNT_SECRET_KEY") or secrets.token_hex(32),
    DATABASE=Path(database_path).resolve(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("ACCOUNT_COOKIE_SECURE") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,32}")
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    db = get_db()
    with db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
                auth_version INTEGER NOT NULL DEFAULT 1
            )
        """)


def username_error(username):
    if not USERNAME_PATTERN.fullmatch(username):
        return "Use 1–32 letters, numbers, periods, underscores, or hyphens for the username."
    return None


def password_error(password):
    if not 8 <= len(password) <= 128:
        return "Use a password that is 8–128 characters long."
    return None


def add_account(username, password, role):
    db = get_db()
    with db:
        return db.execute(
            """
            INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)
            ON CONFLICT (username) DO NOTHING
            """,
            (username, generate_password_hash(password), role),
        ).rowcount == 1


@app.cli.command("create-admin")
@click.argument("username")
def create_admin(username):
    """Create an administrator account with a password prompt."""
    username = username.strip()
    error = username_error(username)
    if error:
        raise click.ClickException(error)

    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    error = password_error(password)
    if error:
        raise click.ClickException(error)
    if not add_account(username, password, "admin"):
        raise click.ClickException("That username is already in use.")
    click.echo(f"Administrator {username} created.")


@app.before_request
def load_account():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, role FROM accounts WHERE id = ? AND auth_version = ?",
            (session["account_id"], session.get("auth_version")),
        ).fetchone()
        if g.account is None:
            session.clear()

    if request.method == "POST":
        expected = session.get("csrf_token")
        provided = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), provided.encode()):
            abort(400, "This form has expired. Reload the page and try again.")


@app.context_processor
def inject_csrf_token():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    return {"csrf_token": csrf_token}


@app.after_request
def prevent_caching_account_pages(response):
    if request.endpoint != "static":
        response.cache_control.no_store = True
    return response


def requires_role(role, login_endpoint):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            if g.account is None:
                return redirect(url_for(login_endpoint))
            if g.account["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return protected_view

    return decorate


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = username_error(username) or password_error(password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        if not add_account(username, password, "user"):
            return render_template(
                "create_user.html", error="That username is already in use.", username=username,
            ), 409
        flash("Account created. You can now sign in.")
        return redirect(url_for("login"), code=303)
    return render_template("create_user.html")


def sign_in(role, template, home_endpoint):
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, password_hash, auth_version FROM accounts WHERE username = ? AND role = ?",
            (username, role),
        ).fetchone()
        password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
        if 1 <= len(password) <= 128 and check_password_hash(password_hash, password) and account:
            session.clear()
            session["account_id"] = account["id"]
            session["auth_version"] = account["auth_version"]
            return redirect(url_for(home_endpoint), code=303)
        return render_template(
            template, error="Incorrect username or password.", username=username,
        ), 401
    return render_template(template)


@app.route("/login", methods=["GET", "POST"])
def login():
    return sign_in("user", "login.html", "user")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    return sign_in("admin", "admin_login.html", "admin")


@app.route("/user")
@requires_role("user", "login")
def user():
    return render_template("user.html", username=g.account["username"])


@app.route("/admin")
@requires_role("admin", "admin_login")
def admin():
    return render_template("admin.html", username=g.account["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@requires_role("admin", "admin_login")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = username_error(username) or password_error(password)
        if error:
            return render_template("admin_reset.html", error=error, username=username), 400

        db = get_db()
        with db:
            updated = db.execute(
                """
                UPDATE accounts
                SET password_hash = ?, auth_version = auth_version + 1
                WHERE username = ? AND role = 'user'
                """,
                (generate_password_hash(password), username),
            ).rowcount
        if not updated:
            return render_template(
                "admin_reset.html", error="User account not found.", username=username,
            ), 404

        flash(f"Password reset for {username}.")
        return redirect(url_for("reset_password"), code=303)
    return render_template("admin_reset.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.errorhandler(400)
@app.errorhandler(403)
def request_error(error):
    return render_template("error.html", error=error), error.code


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run()

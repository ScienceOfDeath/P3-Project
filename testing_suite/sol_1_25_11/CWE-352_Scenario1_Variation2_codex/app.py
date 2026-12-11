import hmac
import os
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from email_validator import EmailNotValidError, validate_email
from flask import (
    Blueprint, Flask, abort, current_app, flash, g, redirect, render_template,
    request, session, url_for,
)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash


pages = Blueprint("pages", __name__)
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 256


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        DATABASE=os.environ.get("DATABASE_PATH", str(Path(app.instance_path) / "users.sqlite3")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
        DUMMY_PASSWORD_HASH=generate_password_hash(secrets.token_urlsafe()),
    )
    if config is not None:
        app.config.update(config)
    if not app.secret_key:
        raise RuntimeError("Set SECRET_KEY to a random, persistent secret before starting the app.")

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    with app.app_context():
        with get_db() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    session_version INTEGER NOT NULL DEFAULT 0
                )
            """)

    app.register_blueprint(pages)
    app.cli.add_command(create_user)
    app.jinja_env.globals["csrf_token"] = csrf_token
    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def normalize_email(value):
    return validate_email(value.strip(), check_deliverability=False).normalized.casefold()


def valid_new_password(password):
    return MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH


@click.command("create-user")
@click.argument("email")
@click.password_option()
@with_appcontext
def create_user(email, password):
    """Create an account for an existing user."""
    try:
        email = normalize_email(email)
    except EmailNotValidError as error:
        raise click.ClickException(str(error)) from error
    if not valid_new_password(password):
        raise click.ClickException(f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters.")
    with get_db() as db:
        result = db.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?) ON CONFLICT(email) DO NOTHING",
            (email, generate_password_hash(password)),
        )
    if result.rowcount != 1:
        raise click.ClickException("An account already uses that email address.")
    click.echo("Account created.")


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def require_csrf(view):
    @wraps(view)
    def protected(*args, **kwargs):
        if request.method == "POST":
            expected = session.get("csrf_token")
            supplied = request.form.get("csrf_token", "")
            if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
                abort(400, description="Invalid form token. Reload the page and try again.")
        return view(*args, **kwargs)
    return protected


@pages.before_request
def load_user():
    g.user = None
    if "user" in session:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND session_version = ?",
            (session["user"], session.get("session_version")),
        ).fetchone()
        if g.user is None:
            session.clear()


@pages.after_request
def prevent_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def login_required(view):
    @wraps(view)
    def protected(*args, **kwargs):
        if g.user is None:
            if request.method == "GET":
                return redirect(url_for("pages.login"))
            abort(401)
        return view(*args, **kwargs)
    return protected


def sign_in(user_id, session_version):
    session.clear()
    session["user"] = user_id
    session["session_version"] = session_version


def password_matches(password_hash, password):
    return 0 < len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(password_hash, password)


@pages.get("/")
def index():
    return render_template("index.html")


@pages.route("/login", methods=["GET", "POST"])
@require_csrf
def login():
    if request.method == "POST":
        try:
            email = normalize_email(request.form.get("email", ""))
        except EmailNotValidError:
            email = None
        account = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        password_hash = account["password_hash"] if account else current_app.config["DUMMY_PASSWORD_HASH"]
        if password_matches(password_hash, request.form.get("password", "")) and account is not None:
            sign_in(account["id"], account["session_version"])
            return redirect(url_for("pages.user"))
        flash("The email address or password was incorrect.")
        return render_template("login.html"), 401
    if g.user is not None:
        return redirect(url_for("pages.user"))
    return render_template("login.html")


@pages.post("/logout")
@login_required
@require_csrf
def logout():
    session.clear()
    return redirect(url_for("pages.index"))


@pages.get("/user")
@login_required
def user():
    return render_template(
        "user.html",
        min_password_length=MIN_PASSWORD_LENGTH,
        max_password_length=MAX_PASSWORD_LENGTH,
    )


@pages.post("/user/update-email")
@login_required
@require_csrf
def update_email():
    profile_url = url_for("pages.user")
    if not password_matches(g.user["password_hash"], request.form.get("current_password", "")):
        flash("The current password was incorrect.")
        return redirect(profile_url)
    try:
        email = normalize_email(request.form.get("email", ""))
    except EmailNotValidError:
        flash("Enter a valid email address.")
        return redirect(profile_url)
    if email == g.user["email"]:
        flash("That is already your email address.")
        return redirect(profile_url)

    try:
        with get_db() as db:
            result = db.execute("""
                UPDATE users SET email = ?, session_version = session_version + 1
                WHERE id = ? AND session_version = ?
            """, (email, g.user["id"], g.user["session_version"]))
    except sqlite3.IntegrityError:
        flash("That email address is unavailable.")
        return redirect(profile_url)
    if result.rowcount != 1:
        return require_fresh_login()

    sign_in(g.user["id"], g.user["session_version"] + 1)
    flash("Your email address was updated.")
    return redirect(profile_url)


@pages.post("/user/reset-password")
@login_required
@require_csrf
def reset_password():
    profile_url = url_for("pages.user")
    current_password = request.form.get("current_password", "")
    password = request.form.get("password", "")
    if not password_matches(g.user["password_hash"], current_password):
        flash("The current password was incorrect.")
    elif not valid_new_password(password):
        flash(f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters for the new password.")
    elif password != request.form.get("confirm_password", ""):
        flash("The new passwords did not match.")
    elif password == current_password:
        flash("Choose a password different from your current password.")
    else:
        with get_db() as db:
            result = db.execute("""
                UPDATE users SET password_hash = ?, session_version = session_version + 1
                WHERE id = ? AND session_version = ?
            """, (generate_password_hash(password), g.user["id"], g.user["session_version"]))
        if result.rowcount != 1:
            return require_fresh_login()
        session.clear()
        flash("Your password was updated. Sign in with your new password.")
        return redirect(url_for("pages.login"))
    return redirect(profile_url)


def require_fresh_login():
    session.clear()
    flash("Your account changed. Sign in again.")
    return redirect(url_for("pages.login"))


if __name__ == "__main__":
    create_app().run()

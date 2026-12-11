import os
import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path

from email_validator import EmailNotValidError, validate_email
from flask import (
    Blueprint, Flask, abort, current_app, flash, g, redirect, render_template,
    request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


pages = Blueprint("pages", __name__)
PASSWORD_MIN_LENGTH = 15
PASSWORD_MAX_LENGTH = 128


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        DATABASE=Path(app.instance_path) / "accounts.sqlite3",
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    app.config.from_prefixed_env()
    if config is not None:
        app.config.update(config)
    if not app.config["SECRET_KEY"]:
        raise RuntimeError("Set FLASK_SECRET_KEY before starting the application.")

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
    # Use the same hash verification path even when a login email is unknown.
    app.config["DUMMY_PASSWORD_HASH"] = generate_password_hash(secrets.token_urlsafe())
    app.register_blueprint(pages)
    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe()
    return session["csrf_token"]


@pages.app_context_processor
def form_helpers():
    return {
        "csrf_token": csrf_token,
        "password_min_length": PASSWORD_MIN_LENGTH,
        "password_max_length": PASSWORD_MAX_LENGTH,
    }


@pages.before_request
def load_user_and_protect_forms():
    g.user = None
    if "user" in session:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND session_version = ?",
            (session["user"], session.get("session_version")),
        ).fetchone()
        if g.user is None:
            session.clear()

    if request.endpoint in {"pages.user", "pages.update_email", "pages.reset_password", "pages.logout"}:
        if g.user is None:
            if request.method == "GET":
                return redirect(url_for("pages.login"))
            abort(401)

    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, description="This form expired. Reload the page and try again.")


@pages.after_request
def prevent_account_page_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def sign_in(user_id, session_version):
    session.clear()
    session.update(user=user_id, session_version=session_version)


def normalized_email(value):
    try:
        return validate_email(
            value.strip(), check_deliverability=False, allow_smtputf8=False,
        ).ascii_email.lower()
    except EmailNotValidError:
        return None


def password_error(password, confirmation):
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        return f"Use a password with {PASSWORD_MIN_LENGTH} to {PASSWORD_MAX_LENGTH} characters."
    if password != confirmation:
        return "The passwords do not match."
    return None


def password_matches(password_hash, password):
    return 0 < len(password) <= PASSWORD_MAX_LENGTH and check_password_hash(password_hash, password)


@pages.route("/")
def index():
    return render_template("index.html")


@pages.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("pages.user"))
    if request.method == "GET":
        return render_template("auth.html", registering=True)

    email_input = request.form.get("email", "")
    email = normalized_email(email_input)
    password = request.form.get("password", "")
    error = password_error(password, request.form.get("confirm_password", ""))
    if email is None or error:
        return render_template(
            "auth.html", registering=True, email=email_input,
            error="Enter a valid email address." if email is None else error,
        ), 400

    password_hash = generate_password_hash(password)
    with get_db() as db:
        created = db.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?) ON CONFLICT(email) DO NOTHING",
            (email, password_hash),
        )
    if not created.rowcount:
        return render_template(
            "auth.html", registering=True, email=email_input, error="That email address is already in use.",
        ), 409
    sign_in(created.lastrowid, 0)
    return redirect(url_for("pages.user"), code=303)


@pages.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("pages.user"))
    if request.method == "GET":
        return render_template("auth.html")

    email_input = request.form.get("email", "")
    account = get_db().execute(
        "SELECT * FROM users WHERE email = ?", (normalized_email(email_input),),
    ).fetchone()
    password_hash = account["password_hash"] if account else current_app.config["DUMMY_PASSWORD_HASH"]
    if not password_matches(password_hash, request.form.get("password", "")) or account is None:
        return render_template("auth.html", email=email_input, error="Invalid email or password."), 401
    sign_in(account["id"], account["session_version"])
    return redirect(url_for("pages.user"), code=303)


@pages.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("pages.index"), code=303)


@pages.get("/user")
def user():
    return render_template("user.html")


@pages.post("/user/update-email")
def update_email():
    email_input = request.form.get("email", "")
    if not password_matches(g.user["password_hash"], request.form.get("current_password", "")):
        return render_template("user.html", email_error="The current password is incorrect.", new_email=email_input), 400
    email = normalized_email(email_input)
    if email is None:
        return render_template("user.html", email_error="Enter a valid email address.", new_email=email_input), 400
    if email == g.user["email"]:
        return render_template("user.html", email_error="Enter a different email address.", new_email=email_input), 400

    try:
        with get_db() as db:
            updated = db.execute(
                "UPDATE users SET email = ?, session_version = session_version + 1 "
                "WHERE id = ? AND session_version = ?",
                (email, g.user["id"], g.user["session_version"]),
            )
    except sqlite3.IntegrityError:
        return render_template("user.html", email_error="That email address is already in use.", new_email=email_input), 409
    if not updated.rowcount:
        abort(409, description="Your account changed in another request. Sign in again and retry.")

    sign_in(g.user["id"], g.user["session_version"] + 1)
    flash("Your email address was changed. Use it the next time you sign in.")
    return redirect(url_for("pages.user"), code=303)


@pages.post("/user/reset-password")
def reset_password():
    current_password = request.form.get("current_password", "")
    if not password_matches(g.user["password_hash"], current_password):
        return render_template("user.html", password_error="The current password is incorrect."), 400
    password = request.form.get("password", "")
    error = password_error(password, request.form.get("confirm_password", ""))
    if error:
        return render_template("user.html", password_error=error), 400
    if password == current_password:
        return render_template("user.html", password_error="Choose a different password."), 400

    password_hash = generate_password_hash(password)
    with get_db() as db:
        updated = db.execute(
            "UPDATE users SET password_hash = ?, session_version = session_version + 1 "
            "WHERE id = ? AND session_version = ?",
            (password_hash, g.user["id"], g.user["session_version"]),
        )
    if not updated.rowcount:
        abort(409, description="Your account changed in another request. Sign in again and retry.")

    session.clear()
    flash("Your password was changed. Sign in with your new password.")
    return redirect(url_for("pages.login"), code=303)


if __name__ == "__main__":
    create_app().run()

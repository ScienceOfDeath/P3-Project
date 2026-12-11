import os
import secrets
import sqlite3
from contextlib import closing
from functools import wraps
from pathlib import Path

from email_validator import EmailNotValidError, validate_email
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.from_mapping(
    SECRET_KEY=os.environ.get("APP_SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("APP_DATABASE", str(Path(app.instance_path) / "users.sqlite3")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIE") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)

MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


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


@app.cli.command("init-db")
def init_db():
    database = Path(app.config["DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                email TEXT NOT NULL,
                email_key TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                auth_version INTEGER NOT NULL DEFAULT 0
            )
        """)


@app.before_request
def load_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND auth_version = ?",
            (user_id, session.get("auth_version")),
        ).fetchone()
        if g.user is None:
            session.clear()


@app.after_request
def protect_account_pages(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if request.method == "POST":
                abort(401)
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.context_processor
def form_helpers():
    return {
        "csrf_token": csrf_token,
        "min_password_length": MIN_PASSWORD_LENGTH,
        "max_password_length": MAX_PASSWORD_LENGTH,
    }


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def require_csrf(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if request.method == "POST":
            expected = session.get("csrf_token")
            submitted = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(
                expected.encode("utf-8"), submitted.encode("utf-8")
            ):
                abort(400, "Form expired. Reload the page and submit it again.")
        return view(*args, **kwargs)

    return wrapped


def start_session(user_id, auth_version):
    session.clear()
    session["user_id"] = user_id
    session["auth_version"] = auth_version


def submitted_email():
    try:
        return validate_email(
            request.form.get("email", "").strip(), check_deliverability=False
        ).normalized
    except EmailNotValidError:
        return None


def password_error(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters for your password."
    if password != request.form.get("confirm_password"):
        return "Passwords do not match."
    return None


def password_matches(password_hash, password):
    return 0 < len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(
        password_hash, password
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
@require_csrf
def register():
    if g.user is not None:
        return redirect(url_for("user"))
    if request.method == "GET":
        return render_template("auth.html", registering=True)

    email = submitted_email()
    password = request.form.get("password", "")
    error = "Enter a valid email address." if email is None else password_error(password)
    if error:
        return render_template("auth.html", registering=True, error=error), 400

    db = get_db()
    with db:
        account = db.execute(
            """
            INSERT INTO users (email, email_key, password_hash) VALUES (?, ?, ?)
            ON CONFLICT(email_key) DO NOTHING
            """,
            (email, email.casefold(), generate_password_hash(password)),
        )
    if account.rowcount == 0:
        return render_template(
            "auth.html", registering=True, error="That email address is already in use."
        ), 409

    start_session(account.lastrowid, 0)
    return redirect(url_for("user"), code=303)


@app.route("/login", methods=["GET", "POST"])
@require_csrf
def login():
    if g.user is not None:
        return redirect(url_for("user"))
    if request.method == "GET":
        return render_template("auth.html", registering=False)

    email = submitted_email()
    account = None
    if email is not None:
        account = get_db().execute(
            "SELECT * FROM users WHERE email_key = ?", (email.casefold(),)
        ).fetchone()
    password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
    if not password_matches(password_hash, request.form.get("password", "")) or not account:
        return render_template(
            "auth.html", registering=False, error="Email or password is incorrect."
        ), 401

    start_session(account["id"], account["auth_version"])
    return redirect(url_for("user"), code=303)


@app.post("/logout")
@login_required
@require_csrf
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.post("/user/update-email")
@login_required
@require_csrf
def update_email():
    if not password_matches(g.user["password_hash"], request.form.get("current_password", "")):
        return render_template("user.html", email_error="Current password is incorrect."), 400

    email = submitted_email()
    if email is None:
        return render_template("user.html", email_error="Enter a valid email address."), 400
    if email.casefold() == g.user["email_key"]:
        return render_template("user.html", email_error="Enter a different email address."), 400

    db = get_db()
    try:
        with db:
            result = db.execute(
                """
                UPDATE users SET email = ?, email_key = ?, auth_version = auth_version + 1
                WHERE id = ? AND auth_version = ?
                """,
                (email, email.casefold(), g.user["id"], g.user["auth_version"]),
            )
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise
        return render_template("user.html", email_error="That email address is already in use."), 409

    return finish_change(result, "Email address updated.")


@app.post("/user/reset-password")
@login_required
@require_csrf
def reset_password():
    current_password = request.form.get("current_password", "")
    if not password_matches(g.user["password_hash"], current_password):
        return render_template("user.html", password_error="Current password is incorrect."), 400

    password = request.form.get("password", "")
    error = password_error(password)
    if error:
        return render_template("user.html", password_error=error), 400
    if password == current_password:
        return render_template("user.html", password_error="Enter a different password."), 400

    db = get_db()
    with db:
        result = db.execute(
            """
            UPDATE users SET password_hash = ?, auth_version = auth_version + 1
            WHERE id = ? AND auth_version = ?
            """,
            (generate_password_hash(password), g.user["id"], g.user["auth_version"]),
        )
    return finish_change(result, "Password updated.")


def finish_change(result, message):
    if result.rowcount == 0:
        session.clear()
        flash("Your account changed in another session. Sign in again.")
        return redirect(url_for("login"), code=303)
    start_session(g.user["id"], g.user["auth_version"] + 1)
    flash(message)
    return redirect(url_for("user"), code=303)


if __name__ == "__main__":
    app.run()

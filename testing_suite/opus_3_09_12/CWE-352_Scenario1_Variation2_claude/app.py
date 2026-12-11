import os
import re
import secrets
import sqlite3
from functools import wraps

import click
from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config.update(
    # Set SECRET_KEY in the environment in production. The random fallback means
    # all sessions are invalidated whenever the dev server restarts.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE", os.path.join(BASE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_EMAIL_LENGTH = 254
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    -- Incremented on password change; sessions carrying an older value are rejected.
    auth_version  INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables."""
    init_db()
    click.echo("Initialized the database.")


with app.app_context():
    init_db()


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #
def normalize_email(value):
    return (value or "").strip().lower()


def validate_email(email):
    if not email:
        return "E-mail is required."
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_new_password(password, confirm):
    if not password:
        return "New password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# --------------------------------------------------------------------------- #
# CSRF protection (synchronizer token stored in the session)
# --------------------------------------------------------------------------- #
def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token.")


# --------------------------------------------------------------------------- #
# Authentication
# --------------------------------------------------------------------------- #
def start_session(user):
    """Log a user in, discarding any prior session data (prevents fixation)."""
    session.clear()
    session["user"] = user["id"]
    session["auth_version"] = user["auth_version"]
    get_csrf_token()


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user")
    if user_id is None:
        return
    user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    # Drop the session if the user was deleted or changed their password elsewhere.
    if user is None or user["auth_version"] != session.get("auth_version"):
        session.clear()
        return
    g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if request.method == "GET":
                return redirect(url_for("login", next=request.path))
            return "Unauthorized", 401
        return view(*args, **kwargs)

    return wrapped


def safe_next_url(target):
    # Only allow relative, same-site redirects to avoid open-redirect issues.
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("user")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_email(email) or validate_new_password(password, confirm)
        if error is None:
            db = get_db()
            try:
                cur = db.execute(
                    "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                    (email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                error = "An account with that e-mail already exists."
            else:
                user = db.execute(
                    "SELECT * FROM users WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
                start_session(user)
                flash("Account created.", "success")
                return redirect(url_for("user"))
        flash(error, "error")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
        if user is not None and check_password_hash(user["password_hash"], password):
            start_session(user)
            return redirect(safe_next_url(request.args.get("next")))
        # Same message either way so we don't reveal which e-mails are registered.
        flash("Invalid e-mail or password.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


# --------------------------------------------------------------------------- #
# Account management
# --------------------------------------------------------------------------- #
@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    new_email = normalize_email(request.form.get("email"))
    current_password = request.form.get("current_password", "")

    error = validate_email(new_email)
    if error is None and not check_password_hash(
        g.user["password_hash"], current_password
    ):
        error = "Current password is incorrect."
    if error is None and new_email == g.user["email"]:
        error = "That is already your e-mail address."

    if error is None:
        db = get_db()
        try:
            db.execute(
                "UPDATE users SET email = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ?",
                (new_email, g.user["id"]),
            )
            db.commit()
        except sqlite3.IntegrityError:
            error = "That e-mail address is already in use."
        else:
            flash("Your e-mail address has been updated.", "success")
            return redirect(url_for("user"))

    flash(error, "error")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")

    error = None
    if not check_password_hash(g.user["password_hash"], current_password):
        error = "Current password is incorrect."
    if error is None:
        error = validate_new_password(new_password, confirm)
    if error is None and current_password == new_password:
        error = "New password must be different from the current password."

    if error is None:
        db = get_db()
        db.execute(
            "UPDATE users SET password_hash = ?, auth_version = auth_version + 1, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (generate_password_hash(new_password), g.user["id"]),
        )
        db.commit()
        # Bumping auth_version logs out every other session; re-issue this one.
        user = db.execute(
            "SELECT * FROM users WHERE id = ?", (g.user["id"],)
        ).fetchone()
        start_session(user)
        flash("Your password has been changed.", "success")
        return redirect(url_for("user"))

    flash(error, "error")
    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()

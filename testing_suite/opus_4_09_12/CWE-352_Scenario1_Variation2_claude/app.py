import os
import re
import secrets
import sqlite3
from functools import wraps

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

app = Flask(__name__)

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
# Set SECRET_KEY in the environment for production. Without it, a random key is
# generated at startup, which logs everyone out whenever the server restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get(
    "DATABASE", os.path.join(app.root_path, "app.db")
)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Enable when serving over HTTPS:
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_EMAIL_LENGTH = 254
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Used so that logging in with an unknown e-mail takes as long as a wrong
# password, which makes it harder to discover which e-mails are registered.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    email            TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash    TEXT    NOT NULL,
    session_version  INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        db.commit()


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #
def normalize_email(value):
    return (value or "").strip().lower()


def validate_email(email):
    """Return an error message, or None if the e-mail is valid."""
    if not email:
        return "E-mail is required."
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_password(password):
    """Return an error message, or None if the password is acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


# --------------------------------------------------------------------------- #
# Session / authentication
# --------------------------------------------------------------------------- #
def log_in(user):
    # Clear the old session to avoid session fixation, then store identity.
    session.clear()
    session["user"] = user["id"]
    session["session_version"] = user["session_version"]


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user")
    if user_id is None:
        return
    user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    # If the user was deleted, or their password changed since this session
    # was created, the session is no longer valid.
    if user is None or user["session_version"] != session.get("session_version"):
        session.clear()
        return
    g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if request.method == "POST":
                return "Unauthorized", 401
            flash("Please log in first.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def safe_next_url(target):
    # Only allow redirects to local paths (prevents open redirects).
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("user")


# --------------------------------------------------------------------------- #
# CSRF protection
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
# Routes
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_email(email) or validate_password(password)
        if error is None and password != confirm:
            error = "Passwords do not match."

        if error is None:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                    (email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                error = "An account with that e-mail already exists."
            else:
                user = db.execute(
                    "SELECT * FROM users WHERE email = ?", (email,)
                ).fetchone()
                log_in(user)
                flash("Account created. Welcome!", "success")
                return redirect(url_for("user"))

        flash(error, "error")
        return render_template("register.html", email=email), 400

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")

        user = get_db().execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
        password_hash = user["password_hash"] if user else _DUMMY_HASH

        if check_password_hash(password_hash, password) and user is not None:
            log_in(user)
            flash("Logged in.", "success")
            return redirect(safe_next_url(request.args.get("next")))

        flash("Incorrect e-mail or password.", "error")
        return render_template("login.html", email=email), 401

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    new_email = normalize_email(request.form.get("email"))
    current_password = request.form.get("current_password", "")

    # Re-authenticate: changing the e-mail is a sensitive account change.
    if not check_password_hash(g.user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_email(new_email)
    if error is None and new_email == g.user["email"]:
        error = "That is already your e-mail address."
    if error:
        flash(error, "error")
        return redirect(url_for("user"))

    db = get_db()
    try:
        db.execute(
            "UPDATE users SET email = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (new_email, g.user["id"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        flash("That e-mail address is already in use.", "error")
        return redirect(url_for("user"))

    flash("Your e-mail address has been updated.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(g.user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_password(new_password)
    if error is None and new_password != confirm_password:
        error = "New passwords do not match."
    if error is None and new_password == current_password:
        error = "New password must be different from the current password."
    if error:
        flash(error, "error")
        return redirect(url_for("user"))

    db = get_db()
    # Bumping session_version invalidates every other existing session for
    # this user (e.g. on other devices).
    db.execute(
        """UPDATE users
           SET password_hash = ?,
               session_version = session_version + 1,
               updated_at = CURRENT_TIMESTAMP
           WHERE id = ?""",
        (generate_password_hash(new_password), g.user["id"]),
    )
    db.commit()

    # Keep the current session logged in with a fresh session.
    user = db.execute("SELECT * FROM users WHERE id = ?", (g.user["id"],)).fetchone()
    log_in(user)

    flash("Your password has been changed.", "success")
    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()

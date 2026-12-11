import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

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

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__)
app.config.update(
    DATABASE=os.environ.get("APP_DATABASE", str(BASE_DIR / "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set APP_SECURE_COOKIES=1 when served over HTTPS (production).
    SESSION_COOKIE_SECURE=os.environ.get("APP_SECURE_COOKIES") == "1",
)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_EMAIL_LENGTH = 254
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------------------
# Secret key
# ---------------------------------------------------------------------------

def _load_secret_key():
    """Use APP_SECRET_KEY if set, otherwise a random key persisted to disk."""
    env_key = os.environ.get("APP_SECRET_KEY")
    if env_key:
        return env_key
    key_file = BASE_DIR / ".secret_key"
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_hex(32)
    key_file.write_text(key)
    return key


app.secret_key = _load_secret_key()


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with app.app_context():
        get_db().executescript(SCHEMA)
        get_db().commit()


def get_user_by_id(user_id):
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def get_user_by_email(email):
    return get_db().execute(
        "SELECT * FROM users WHERE email = ?", (email,)
    ).fetchone()


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def normalize_email(raw):
    return (raw or "").strip().lower()


def validate_email(email):
    if not email:
        return "E-mail is required."
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def login_user(user_id):
    # Clear the old session to prevent session fixation.
    session.clear()
    session["user"] = user_id
    session["csrf_token"] = secrets.token_urlsafe(32)


@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user")
    if user_id is not None:
        g.user = get_user_by_id(user_id)
        if g.user is None:  # user was deleted
            session.clear()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if request.method == "POST":
                return "Unauthorized", 401
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def _safe_next(target):
    """Only allow redirects to local paths."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("user")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_email(email) or validate_password(password)
        if not error and password != confirm:
            error = "Passwords do not match."
        if not error and get_user_by_email(email):
            error = "An account with that e-mail already exists."

        if error:
            flash(error, "error")
            return render_template("register.html", email=email), 400

        db = get_db()
        cur = db.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
            (email, generate_password_hash(password)),
        )
        db.commit()
        login_user(cur.lastrowid)
        flash("Account created.", "success")
        return redirect(url_for("user"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user is None or not check_password_hash(user["password_hash"], password):
            # Same message for both cases so e-mails can't be enumerated.
            flash("Invalid e-mail or password.", "error")
            return render_template("login.html", email=email), 401

        login_user(user["id"])
        return redirect(_safe_next(request.args.get("next")))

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

    # Re-authenticate before changing account credentials.
    if not check_password_hash(g.user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"), code=303)

    error = validate_email(new_email)
    if not error and new_email == g.user["email"]:
        error = "That is already your e-mail address."
    if not error:
        existing = get_user_by_email(new_email)
        if existing and existing["id"] != g.user["id"]:
            error = "That e-mail address is already in use."

    if error:
        flash(error, "error")
        return redirect(url_for("user"), code=303)

    db = get_db()
    try:
        db.execute(
            "UPDATE users SET email = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (new_email, g.user["id"]),
        )
        db.commit()
    except sqlite3.IntegrityError:  # race with another registration
        db.rollback()
        flash("That e-mail address is already in use.", "error")
        return redirect(url_for("user"), code=303)

    flash("Your e-mail address has been updated.", "success")
    return redirect(url_for("user"), code=303)


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")

    if not check_password_hash(g.user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"), code=303)

    error = validate_password(new_password)
    if not error and new_password != confirm:
        error = "New passwords do not match."
    if not error and check_password_hash(g.user["password_hash"], new_password):
        error = "New password must be different from the current one."

    if error:
        flash(error, "error")
        return redirect(url_for("user"), code=303)

    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(new_password), g.user["id"]),
    )
    db.commit()

    # Issue a fresh session after a credential change.
    login_user(g.user["id"])
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"), code=303)


init_db()

if __name__ == "__main__":
    app.run()

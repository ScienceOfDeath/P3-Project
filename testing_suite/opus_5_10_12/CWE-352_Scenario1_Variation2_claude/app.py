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
app.config.update(
    # Set SECRET_KEY in the environment for production. The random fallback
    # means sessions are invalidated every time the server restarts.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE", os.path.join(app.root_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Enable when served over HTTPS (should always be the case in production).
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_EMAIL_LENGTH = 254
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")

# Used so that login with an unknown username takes as long as with a known
# one, which avoids leaking which usernames exist via response timing.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT    NOT NULL UNIQUE,
    email           TEXT    NOT NULL UNIQUE,
    password_hash   TEXT    NOT NULL,
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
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
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables."""
    init_db()
    print("Initialized the database.")


with app.app_context():
    init_db()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def email_in_use(email, exclude_user_id=None):
    row = get_db().execute(
        "SELECT id FROM users WHERE email = ? AND id != ?",
        (email, exclude_user_id if exclude_user_id is not None else -1),
    ).fetchone()
    return row is not None


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

def normalize_email(email):
    return (email or "").strip().lower()


def validate_email(email):
    """Return an error message, or None if the email is valid."""
    if not email:
        return "E-mail is required."
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_password(password):
    """Return an error message, or None if the password is acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    return None


# --------------------------------------------------------------------------
# Session / auth helpers
# --------------------------------------------------------------------------

def log_in(user):
    # Clear first to prevent session fixation.
    session.clear()
    session["user_id"] = user["id"]
    session["session_version"] = user["session_version"]
    session["csrf_token"] = secrets.token_urlsafe(32)


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = get_user_by_id(user_id)
    # If the user was deleted, or their password was changed elsewhere
    # (which bumps session_version), this session is no longer valid.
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
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------
# CSRF protection
# --------------------------------------------------------------------------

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
            abort(400, "Invalid or missing CSRF token.")


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-32 characters: letters, digits, '_', '.', '-'."
        elif (error := validate_email(email)) is not None:
            pass
        elif (error := validate_password(password)) is not None:
            pass
        elif password != confirm:
            error = "Passwords do not match."
        elif get_user_by_username(username) is not None:
            error = "That username is already taken."
        elif email_in_use(email):
            error = "That e-mail address is already registered."

        if error is None:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                # Race with a concurrent registration.
                error = "That username or e-mail is already registered."
            else:
                log_in(get_user_by_username(username))
                flash("Account created. Welcome!", "success")
                return redirect(url_for("user"))

        flash(error, "error")
        return render_template("register.html", username=username, email=email), 400

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        password_hash = user["password_hash"] if user else _DUMMY_HASH
        if check_password_hash(password_hash, password) and user is not None:
            log_in(user)
            next_url = request.args.get("next", "")
            # Only allow local redirects to avoid an open redirect.
            if not next_url.startswith("/") or next_url.startswith("//"):
                next_url = url_for("user")
            return redirect(next_url)

        flash("Invalid username or password.", "error")
        return render_template("login.html", username=username), 401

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

    error = None
    if not check_password_hash(g.user["password_hash"], current_password):
        error = "Current password is incorrect."
    elif (error := validate_email(new_email)) is not None:
        pass
    elif new_email == g.user["email"]:
        error = "That is already your e-mail address."
    elif email_in_use(new_email, exclude_user_id=g.user["id"]):
        error = "That e-mail address is already in use."

    if error is not None:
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
    confirm = request.form.get("confirm_password", "")

    error = None
    if not check_password_hash(g.user["password_hash"], current_password):
        error = "Current password is incorrect."
    elif (error := validate_password(new_password)) is not None:
        pass
    elif new_password != confirm:
        error = "New passwords do not match."
    elif new_password == current_password:
        error = "New password must be different from the current password."

    if error is not None:
        flash(error, "error")
        return redirect(url_for("user"))

    db = get_db()
    # Bumping session_version invalidates every other session for this user.
    db.execute(
        "UPDATE users SET password_hash = ?, session_version = session_version + 1, "
        "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(new_password), g.user["id"]),
    )
    db.commit()

    # Keep the current session alive, with a fresh session id and CSRF token.
    log_in(get_user_by_id(g.user["id"]))
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()

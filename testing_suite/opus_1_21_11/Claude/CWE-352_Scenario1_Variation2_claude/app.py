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

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    # Fallback for local development only: sessions won't survive a restart.
    secret_key = secrets.token_hex(32)
    app.logger.warning("SECRET_KEY not set - using a random key (dev only).")

app.config.update(
    SECRET_KEY=secret_key,
    DATABASE=os.environ.get("DATABASE", os.path.join(app.root_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 in production (requires HTTPS).
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
EMAIL_MAX_LENGTH = 254
# Pragmatic sanity check; real ownership is proven by sending a confirmation mail.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Used to keep login timing constant when the e-mail does not exist.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    -- Bumped whenever credentials change; invalidates all existing sessions.
    auth_version  INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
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
        get_db().executescript(SCHEMA)
        get_db().commit()


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables."""
    init_db()
    print("Database initialised.")


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
def normalize_email(raw):
    return (raw or "").strip().lower()


def validate_email(email):
    if not email:
        return "E-mail is required."
    if len(email) > EMAIL_MAX_LENGTH or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_password(password):
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"Password must be at most {PASSWORD_MAX_LENGTH} characters."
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
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token.")


# ---------------------------------------------------------------------------
# Authentication helpers
# ---------------------------------------------------------------------------
def start_session(user):
    # Clear first to prevent session fixation, then issue a fresh CSRF token.
    session.clear()
    session["user"] = user["id"]
    session["auth_version"] = user["auth_version"]
    get_csrf_token()


@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user")
    if user_id is None:
        return
    user = get_db().execute(
        "SELECT id, email, password_hash, auth_version FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    # Drop sessions for deleted users or after a password change elsewhere.
    if user is None or user["auth_version"] != session.get("auth_version"):
        session.clear()
        return
    g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if request.method == "GET":
                return redirect(url_for("login"))
            return "Unauthorized", 401
        return view(*args, **kwargs)

    return wrapped


@app.after_request
def no_cache_for_authenticated_pages(response):
    if g.get("user") is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# Routes: public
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

        if not error:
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
                    "SELECT id, auth_version FROM users WHERE id = ?",
                    (cur.lastrowid,),
                ).fetchone()
                start_session(user)
                flash("Account created.", "success")
                return redirect(url_for("user"))

        flash(error, "error")
        return render_template("register.html", email=email), 400

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")

        user = get_db().execute(
            "SELECT id, password_hash, auth_version FROM users WHERE email = ?",
            (email,),
        ).fetchone()

        # Always run a hash check so response time doesn't reveal whether
        # the e-mail exists.
        stored_hash = user["password_hash"] if user else _DUMMY_HASH
        if check_password_hash(stored_hash, password) and user is not None:
            start_session(user)
            return redirect(url_for("user"))

        flash("Invalid e-mail or password.", "error")
        return render_template("login.html", email=email), 401

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Routes: authenticated user
# ---------------------------------------------------------------------------
@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    new_email = normalize_email(request.form.get("new_email"))
    current_password = request.form.get("current_password", "")

    # Re-authenticate: a hijacked session alone must not allow account takeover.
    if not check_password_hash(g.user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"), code=303)

    error = validate_email(new_email)
    if not error and new_email == g.user["email"].lower():
        error = "That is already your e-mail address."
    if error:
        flash(error, "error")
        return redirect(url_for("user"), code=303)

    db = get_db()
    try:
        db.execute(
            "UPDATE users SET email = ? WHERE id = ?", (new_email, g.user["id"])
        )
        db.commit()
    except sqlite3.IntegrityError:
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
    if not error and new_password == current_password:
        error = "New password must be different from the current password."
    if error:
        flash(error, "error")
        return redirect(url_for("user"), code=303)

    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, auth_version = auth_version + 1 "
        "WHERE id = ?",
        (generate_password_hash(new_password), g.user["id"]),
    )
    db.commit()

    # Every other session is now invalid; re-issue this one so the user
    # stays logged in here.
    user = db.execute(
        "SELECT id, auth_version FROM users WHERE id = ?", (g.user["id"],)
    ).fetchone()
    start_session(user)

    flash("Your password has been changed.", "success")
    return redirect(url_for("user"), code=303)


init_db()

if __name__ == "__main__":
    app.run()

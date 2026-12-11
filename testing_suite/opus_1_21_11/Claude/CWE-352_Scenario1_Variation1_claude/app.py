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
    # Set SECRET_KEY in the environment for any real deployment. The random
    # fallback means every restart logs all users out.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE", str(BASE_DIR / "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when served over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    with app.open_resource("schema.sql") as f:
        db.executescript(f.read().decode("utf-8"))
    db.commit()


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    init_db()
    print("Database initialised.")


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_email(email):
    return get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EMAIL_LENGTH = 254
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def normalize_email(raw):
    return (raw or "").strip().lower()


def validate_email(email):
    """Return an error message, or None if the address is acceptable."""
    if not email:
        return "E-mail address is required."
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
# Sessions, CSRF and authentication
# --------------------------------------------------------------------------- #

# Used to equalise timing when a login e-mail does not exist, so response time
# does not reveal which addresses are registered.
_DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(16))


def get_csrf_token():
    token = session.get("_csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("_csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = get_user_by_id(user_id)
    # Reject sessions for deleted users or issued before the last password change.
    if user is None or user["auth_version"] != session.get("auth_version"):
        session.clear()
        return
    g.user = user


def start_session(user_id, auth_version):
    """Issue a fresh session (prevents session fixation)."""
    session.clear()
    session["user_id"] = user_id
    session["auth_version"] = auth_version


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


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
                cur = db.execute(
                    "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                    (email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                error = "An account with that e-mail address already exists."
            else:
                start_session(cur.lastrowid, 0)
                flash("Account created. Welcome!", "success")
                return redirect(url_for("user"))

        flash(error, "error")

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")

        user = get_user_by_email(email)
        password_hash = user["password_hash"] if user else _DUMMY_PASSWORD_HASH
        if check_password_hash(password_hash, password) and user is not None:
            start_session(user["id"], user["auth_version"])
            return redirect(url_for("user"))

        flash("Invalid e-mail address or password.", "error")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    new_email = normalize_email(request.form.get("new_email"))
    current_password = request.form.get("current_password", "")

    # Re-authenticate: a hijacked or unattended session must not be enough to
    # take over the account by changing its e-mail address.
    if not check_password_hash(g.user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_email(new_email)
    if error is None and new_email == g.user["email"]:
        error = "That is already your e-mail address."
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
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(g.user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_password(new_password)
    if error is None and new_password != confirm_password:
        error = "New passwords do not match."
    if error is None and new_password == current_password:
        error = "New password must be different from the current password."
    if error is not None:
        flash(error, "error")
        return redirect(url_for("user"))

    new_auth_version = g.user["auth_version"] + 1
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, auth_version = ?, "
        "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(new_password), new_auth_version, g.user["id"]),
    )
    db.commit()

    # Bumping auth_version logs out every other session; re-issue this one so
    # the user stays logged in here.
    start_session(g.user["id"], new_auth_version)
    flash("Your password has been changed. Other sessions have been logged out.", "success")
    return redirect(url_for("user"))


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run()

from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
# Don't send the session cookie on cross-site POSTs (defence in depth on top of the CSRF token).
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

MIN_PASSWORD_LENGTH = 4
MAX_EMAIL_LENGTH = 254
# Intentionally simple: one "@", no whitespace, and a dot in the domain part.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def normalize_email(email):
    return email.strip().lower()


def email_error(email):
    """Return an error message for an invalid (already normalized) email, or None."""
    if not email or len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def password_error(password):
    """Return an error message for an unacceptable password, or None."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    return None


def email_taken(db, email, exclude_user_id=None):
    row = db.execute(
        "SELECT id FROM users WHERE lower(email) = ? AND id IS NOT ?",
        (email, exclude_user_id),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.before_request
def check_csrf_token():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


def start_session(user_id):
    """Start a fresh session for user_id (prevents session fixation)."""
    session.clear()
    session["user_id"] = user_id
    get_csrf_token()


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        user = get_db().execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
        if user is None:
            # The account no longer exists; drop the stale session.
            session.clear()
            return redirect(url_for("login"))
        g.user = user
        return f(*args, **kwargs)
    return login_required_function


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );
    """)

    db.commit()
    db.close()

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")
        db = get_db()
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif error := email_error(email):
            flash(error)
        elif error := password_error(password):
            flash(error)
        elif email_taken(db, email):
            flash("That e-mail is already in use.")
        else:
            try:
                db.execute("INSERT INTO users (username, email, password) VALUES (?,?,?)", (username, email, generate_password_hash(password)))
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username is taken.")
            else:
                user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                start_session(user["id"])
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")

@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            start_session(row["id"])
            return redirect(url_for("user"))
        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return render_template("index.html")

@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.user)

@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    new_email = normalize_email(request.form.get("email", ""))
    current_password = request.form.get("current_password", "")
    db = get_db()

    if not check_password_hash(g.user["password"], current_password):
        flash("Current password is incorrect.", "error")
    elif error := email_error(new_email):
        flash(error, "error")
    elif new_email == g.user["email"].lower():
        flash("That is already your e-mail address.", "error")
    elif email_taken(db, new_email, exclude_user_id=g.user["id"]):
        flash("That e-mail is already in use.", "error")
    else:
        try:
            db.execute("UPDATE users SET email=? WHERE id=?", (new_email, g.user["id"]))
            db.commit()
        except sqlite3.IntegrityError:
            # Lost a race with another request claiming the same address.
            flash("That e-mail is already in use.", "error")
        else:
            flash("Your e-mail has been updated.", "success")

    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(g.user["password"], current_password):
        flash("Current password is incorrect.", "error")
    elif error := password_error(new_password):
        flash(error, "error")
    elif new_password != confirm_password:
        flash("The new passwords do not match.", "error")
    elif check_password_hash(g.user["password"], new_password):
        flash("The new password must be different from the current one.", "error")
    else:
        db = get_db()
        db.execute("UPDATE users SET password=? WHERE id=?", (generate_password_hash(new_password), g.user["id"]))
        db.commit()
        # Issue a fresh session (and CSRF token) after a credential change.
        start_session(g.user["id"])
        flash("Your password has been changed.", "success")

    return redirect(url_for("user"))

if __name__ == "__main__":
    init_db()
    app.run()

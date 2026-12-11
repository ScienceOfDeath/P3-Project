from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import hashlib
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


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
# Validation helpers
# ---------------------------------------------------------------------------

def normalize_email(email):
    return email.strip().lower()


def validate_email(email):
    """Return an error message, or None if the email is acceptable."""
    if not email or len(email) > 254 or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_password(password):
    """Return an error message, or None if the password is acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


# ---------------------------------------------------------------------------
# Sessions / authentication
# ---------------------------------------------------------------------------

def password_stamp(password_hash):
    """Short fingerprint of the stored password hash.

    Kept in the session so that changing the password invalidates every other
    session for that user (their stamp no longer matches). The hash itself is
    never put in the cookie, since Flask session cookies are signed, not encrypted.
    """
    return hashlib.sha256(password_hash.encode()).hexdigest()[:32]


def start_session(user_row):
    session.clear()  # prevents session fixation
    session["user_id"] = user_row["id"]
    session["pw_stamp"] = password_stamp(user_row["password"])


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    row = get_db().execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if row is None or not secrets.compare_digest(
        session.get("pw_stamp", ""), password_stamp(row["password"])
    ):
        # User deleted or password changed elsewhere -> force re-login.
        session.clear()
        return
    g.user = row


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not sent or not expected or not secrets.compare_digest(sent, expected):
            abort(400, "Invalid or missing CSRF token. Reload the page and try again.")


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
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore", "error")
        elif error := validate_email(email):
            flash(error, "error")
        elif error := validate_password(password):
            flash(error, "error")
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (username, email, password) VALUES (?,?,?)",
                           (username, email, generate_password_hash(password)))
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or e-mail is already in use.", "error")
            else:
                user = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
                start_session(user)
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            start_session(row)
            return redirect(url_for("user"))
        flash("Wrong username or password!", "error")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    new_email = normalize_email(request.form.get("email", ""))
    current_password = request.form.get("current_password", "")

    if not check_password_hash(g.user["password"], current_password):
        flash("Current password is incorrect.", "error")
    elif error := validate_email(new_email):
        flash(error, "error")
    elif new_email == g.user["email"]:
        flash("That is already your e-mail address.", "error")
    else:
        db = get_db()
        try:
            db.execute("UPDATE users SET email=? WHERE id=?", (new_email, g.user["id"]))
            db.commit()
        except sqlite3.IntegrityError:
            flash("That e-mail address is already in use.", "error")
        else:
            flash("Your e-mail address has been updated.", "success")

    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(g.user["password"], current_password):
        flash("Current password is incorrect.", "error")
    elif new_password != confirm_password:
        flash("The new passwords do not match.", "error")
    elif error := validate_password(new_password):
        flash(error, "error")
    elif new_password == current_password:
        flash("The new password must be different from the current one.", "error")
    else:
        db = get_db()
        db.execute("UPDATE users SET password=? WHERE id=?",
                   (generate_password_hash(new_password), g.user["id"]))
        db.commit()
        row = db.execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone()
        # New session for this browser; all other sessions are now invalid.
        start_session(row)
        flash("Your password has been changed.", "success")

    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()

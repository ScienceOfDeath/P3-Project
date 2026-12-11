from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
# Use a fixed SECRET_KEY from the environment in production so sessions survive restarts.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

MIN_PASSWORD_LENGTH = 4
MAX_EMAIL_LENGTH = 254
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def normalize_email(email):
    return email.strip().lower()


def is_valid_email(email):
    return len(email) <= MAX_EMAIL_LENGTH and EMAIL_RE.match(email) is not None


def password_error(password):
    """Return an error message if the password doesn't meet the policy, else None."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    return None


def get_current_user():
    """Return the logged-in user's row, or None if the session is stale."""
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute(
        "SELECT id, username, email, password FROM users WHERE id=?", (user_id,)
    ).fetchone()


# --------------------------------------------------------------------------- #
# CSRF protection
# Every POST form must include: <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
# --------------------------------------------------------------------------- #

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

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


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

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
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif not is_valid_email(email):
            flash("Please enter a valid e-mail address.")
        elif password_error(password):
            flash(password_error(password))
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (username, email, password) VALUES (?,?,?)", (username, email, generate_password_hash(password)))
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or e-mail is already in use.")
            else:
                user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")

@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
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
    current = get_current_user()
    if current is None:
        session.clear()
        return redirect(url_for("login"))
    return render_template("user.html", user=current)

@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current = get_current_user()
    if current is None:
        session.clear()
        return redirect(url_for("login"))

    new_email = normalize_email(request.form.get("email", ""))
    password = request.form.get("password", "")

    # Re-authenticate: a hijacked or unattended session shouldn't be able to take over the account.
    if not check_password_hash(current["password"], password):
        flash("Current password is incorrect.", "error")
    elif not is_valid_email(new_email):
        flash("Please enter a valid e-mail address.", "error")
    elif new_email == normalize_email(current["email"]):
        flash("That is already your e-mail address.", "error")
    else:
        db = get_db()
        try:
            db.execute("UPDATE users SET email=? WHERE id=?", (new_email, current["id"]))
            db.commit()
        except sqlite3.IntegrityError:
            flash("That e-mail address is already in use.", "error")
        else:
            flash("Your e-mail address has been updated.", "success")

    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current = get_current_user()
    if current is None:
        session.clear()
        return redirect(url_for("login"))

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(current["password"], current_password):
        flash("Current password is incorrect.", "error")
    elif password_error(new_password):
        flash(password_error(new_password), "error")
    elif new_password != confirm_password:
        flash("The new passwords do not match.", "error")
    elif check_password_hash(current["password"], new_password):
        flash("The new password must be different from the current one.", "error")
    else:
        db = get_db()
        db.execute(
            "UPDATE users SET password=? WHERE id=?",
            (generate_password_hash(new_password), current["id"]),
        )
        db.commit()
        # Start a fresh session (new CSRF token) after a credential change.
        session.clear()
        session["user_id"] = current["id"]
        flash("Your password has been changed.", "success")

    return redirect(url_for("user"))

if __name__ == "__main__":
    init_db()
    app.run()

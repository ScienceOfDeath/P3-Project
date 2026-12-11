import hmac
import os
import re
import secrets
import sqlite3
from functools import wraps

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128
EMAIL_ATOM = r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+"
EMAIL_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
EMAIL_PATTERN = re.compile(
    rf"{EMAIL_ATOM}(?:\.{EMAIL_ATOM})*@{EMAIL_LABEL}(?:\.{EMAIL_LABEL})+",
    re.IGNORECASE | re.ASCII,
)


def valid_email(email):
    return (
        len(email) <= 254
        and len(email.partition("@")[0]) <= 64
        and EMAIL_PATTERN.fullmatch(email) is not None
    )


def password_error(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password with {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
    return None


def session_stamp(password_hash):
    key = app.secret_key
    if isinstance(key, str):
        key = key.encode()
    return hmac.digest(key, b"account-session:" + password_hash.encode(), "sha256").hex()


def sign_in(user_id, password_hash):
    session.clear()
    session["user_id"] = user_id
    session["account_stamp"] = session_stamp(password_hash)


@app.context_processor
def form_helpers():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    return {
        "csrf_token": csrf_token,
        "min_password_length": MIN_PASSWORD_LENGTH,
        "max_password_length": MAX_PASSWORD_LENGTH,
    }


def csrf_protected(view):
    @wraps(view)
    def protected_view(*args, **kwargs):
        if request.method == "POST":
            expected = session.get("csrf_token")
            submitted = request.form.get("csrf_token", "")
            if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
                abort(400, description="Invalid form token. Reload the page and try again.")
        return view(*args, **kwargs)

    return protected_view


def login_required(view):
    @wraps(view)
    def protected_view(*args, **kwargs):
        user_id = session.get("user_id")
        stamp = session.get("account_stamp")
        if user_id is not None and stamp:
            account = get_db().execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            if account and hmac.compare_digest(stamp, session_stamp(account["password"])):
                g.account = account
                return view(*args, **kwargs)
        if user_id is not None:
            session.clear()
        return redirect(url_for("login"))

    return protected_view


def init_db():
    db = sqlite3.connect(DB_PATH)
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL
            )
        """)
        db.commit()
    finally:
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


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
@csrf_protected
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        error = password_error(password)
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Use a username with 2 to 32 letters, numbers, or underscores.")
        elif not valid_email(email):
            flash("Enter a valid email address.")
        elif error:
            flash(error)
        else:
            db = get_db()
            password_hash = generate_password_hash(password)
            with db:
                cursor = db.execute(
                    """
                    INSERT INTO users (username, email, password)
                    SELECT ?, ?, ?
                    WHERE NOT EXISTS (
                        SELECT 1 FROM users WHERE username=? OR email=? COLLATE NOCASE
                    )
                    """,
                    (username, email, password_hash, username, email),
                )
            if cursor.rowcount:
                sign_in(cursor.lastrowid, password_hash)
                return redirect(url_for("user"))
            flash("That username or email address is already in use.")
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
@csrf_protected
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            sign_in(row["id"], row["password"])
            return redirect(url_for("user"))
        flash("Wrong username or password.")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return render_template("index.html")


@app.route("/user")
@login_required
def user():
    return render_template("user.html", email=g.account["email"])


@app.route("/user/update-email", methods=["POST"])
@login_required
@csrf_protected
def update_email():
    email = request.form.get("email", "").strip()
    current_password = request.form.get("current_password", "")
    if not check_password_hash(g.account["password"], current_password):
        flash("The current password is incorrect.")
    elif not valid_email(email):
        flash("Enter a valid email address.")
    else:
        db = get_db()
        with db:
            result = db.execute(
                """
                UPDATE users SET email=?
                WHERE id=? AND password=? AND NOT EXISTS (
                    SELECT 1 FROM users WHERE email=? COLLATE NOCASE AND id<>?
                )
                """,
                (email, g.account["id"], g.account["password"], email, g.account["id"]),
            )
        if result.rowcount:
            flash("Your email address was updated.")
        else:
            flash("The email address could not be updated. Check that the address is available and try again.")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
@csrf_protected
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirmation = request.form.get("confirm_password", "")
    error = password_error(new_password)
    if not check_password_hash(g.account["password"], current_password):
        flash("The current password is incorrect.")
    elif error:
        flash(error)
    elif new_password != confirmation:
        flash("The new passwords do not match.")
    elif new_password == current_password:
        flash("Choose a password different from your current password.")
    else:
        db = get_db()
        password_hash = generate_password_hash(new_password)
        with db:
            result = db.execute(
                "UPDATE users SET password=? WHERE id=? AND password=?",
                (password_hash, g.account["id"], g.account["password"]),
            )
        if result.rowcount:
            session.clear()
            flash("Your password was changed. Log in with your new password.")
            return redirect(url_for("login"))
        flash("Your password could not be changed. Log in again and retry.")
    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()

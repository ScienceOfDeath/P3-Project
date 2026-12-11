import os
import re
import secrets
import sqlite3
from functools import wraps
from hashlib import sha256

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE") == "1"
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
PASSWORD_LENGTH_ERROR = f"Password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
EMAIL_LOCAL_PART = re.compile(r"[a-zA-Z0-9!#$%&'*+/=?^_\x60{|}~-]+(?:\.[a-zA-Z0-9!#$%&'*+/=?^_\x60{|}~-]+)*")
EMAIL_DOMAIN_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


def valid_email(email):
    local_part, separator, domain = email.rpartition("@")
    labels = domain.split(".")
    return (
        bool(separator)
        and len(email) <= 254
        and len(local_part) <= 64
        and EMAIL_LOCAL_PART.fullmatch(local_part) is not None
        and len(labels) >= 2
        and all(EMAIL_DOMAIN_LABEL.fullmatch(label) for label in labels)
    )


def valid_new_password(password):
    return MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH


def password_version(password_hash):
    return sha256(password_hash.encode()).hexdigest()


def sign_in(user_id, password_hash):
    session.clear()
    session["user_id"] = user_id
    session["password_version"] = password_version(password_hash)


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


@app.before_request
def validate_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            abort(400, description="This form has expired. Go back to the form and try again.")


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        user_id = session.get("user_id")
        if user_id is None:
            return redirect(url_for("login"))
        g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if g.user is None or session.get("password_version") != password_version(g.user["password"]):
            session.clear()
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    try:
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password TEXT NOT NULL
                )
            """)
    finally:
        db.close()


@app.cli.command("init-db")
def init_db_command():
    init_db()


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
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif not valid_email(email):
            flash("Enter a valid email address.")
        elif not valid_new_password(password):
            flash(PASSWORD_LENGTH_ERROR)
        else:
            db = get_db()
            password_hash = generate_password_hash(password)
            try:
                with db:
                    created = db.execute(
                        """INSERT INTO users (username, email, password)
                           SELECT ?, ?, ?
                           WHERE NOT EXISTS (
                               SELECT 1 FROM users WHERE email = ? COLLATE NOCASE
                           )""",
                        (username, email, password_hash, email),
                    )
            except sqlite3.IntegrityError:
                flash("That username is taken.")
            else:
                if created.rowcount:
                    sign_in(created.lastrowid, password_hash)
                    return redirect(url_for("user"))
                flash("That email address is already in use.")
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            sign_in(row["id"], row["password"])
            return redirect(url_for("user"))
        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", account=g.user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    email = request.form.get("email", "").strip()
    current_password = request.form.get("current_password", "")
    if not valid_email(email):
        flash("Enter a valid email address.")
    elif not check_password_hash(g.user["password"], current_password):
        flash("Current password is incorrect.")
    elif email == g.user["email"]:
        flash("That is already your email address.")
    else:
        db = get_db()
        with db:
            changed = db.execute(
                """UPDATE users SET email = ?
                   WHERE id = ? AND password = ?
                     AND NOT EXISTS (
                         SELECT 1 FROM users WHERE email = ? COLLATE NOCASE AND id != ?
                     )""",
                (email, g.user["id"], g.user["password"], email, g.user["id"]),
            )
        if changed.rowcount:
            flash("Email address updated.")
        else:
            flash("Could not update the email address. It may already be in use.")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirmation = request.form.get("confirm_password", "")
    if not valid_new_password(new_password):
        flash(PASSWORD_LENGTH_ERROR)
    elif new_password != confirmation:
        flash("New passwords do not match.")
    elif not check_password_hash(g.user["password"], current_password):
        flash("Current password is incorrect.")
    elif new_password == current_password:
        flash("Choose a password different from your current password.")
    else:
        password_hash = generate_password_hash(new_password)
        db = get_db()
        with db:
            changed = db.execute(
                "UPDATE users SET password = ? WHERE id = ? AND password = ?",
                (password_hash, g.user["id"], g.user["password"]),
            )
        if changed.rowcount:
            sign_in(g.user["id"], password_hash)
            flash("Password changed. Your other sessions have been signed out.")
        else:
            session.clear()
            flash("Your credentials changed. Sign in and try again.")
            return redirect(url_for("login"))
    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()

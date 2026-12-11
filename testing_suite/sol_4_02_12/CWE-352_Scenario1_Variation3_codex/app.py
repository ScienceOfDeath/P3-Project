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
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=16 * 1024,
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128
EMAIL_ATOM = r"[a-zA-Z0-9!#$%&'*+/=?^_`{|}~-]+"
EMAIL_LOCAL_PART = re.compile(rf"{EMAIL_ATOM}(?:\.{EMAIL_ATOM})*")
DOMAIN_LABEL = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
EMAIL_DOMAIN = re.compile(rf"(?:{DOMAIN_LABEL}\.)+{DOMAIN_LABEL}")


def session_password_tag(password_hash):
    key = app.secret_key
    if isinstance(key, str):
        key = key.encode()
    return hmac.digest(key, password_hash.encode(), "sha256").hex()


def start_user_session(user_id, password_hash):
    session.clear()
    session["user_id"] = user_id
    session["password_tag"] = session_password_tag(password_hash)


@app.context_processor
def form_settings():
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
def protect_post_requests():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
            abort(400, description="Invalid form token. Reload the page and submit the form again.")


def validated_email(email):
    email = email.strip()
    local, separator, domain = email.rpartition("@")
    if (
        separator
        and len(email) <= 254
        and len(local) <= 64
        and EMAIL_LOCAL_PART.fullmatch(local)
        and EMAIL_DOMAIN.fullmatch(domain)
    ):
        return f"{local}@{domain.lower()}"
    return None


def email_in_use(db, email, user_id=None):
    return db.execute(
        "SELECT 1 FROM users WHERE email = ? COLLATE NOCASE AND id IS NOT ?",
        (email, user_id),
    ).fetchone() is not None


def valid_new_password(password):
    return MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH


def password_length_message():
    return f"Password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."


def login_required(view):
    @wraps(view)
    def protected_view(*args, **kwargs):
        user_id = session.get("user_id")
        if user_id is None:
            return redirect(url_for("login"))
        account = get_db().execute(
            "SELECT id, username, email, password FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if account is None or session.get("password_tag") != session_password_tag(account["password"]):
            session.clear()
            flash("Please sign in again.")
            return redirect(url_for("login"))
        g.account = account
        return view(*args, **kwargs)
    return protected_view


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


app.cli.command("init-db")(init_db)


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
        email = validated_email(request.form.get("email", ""))
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif email is None:
            flash("Enter a valid email address.")
        elif not valid_new_password(password):
            flash(password_length_message())
        else:
            db = get_db()
            password_hash = generate_password_hash(password)
            try:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    if email_in_use(db, email):
                        flash("That email address is already in use.")
                        return render_template("login.html", mode="signup")
                    cursor = db.execute(
                        "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                        (username, email, password_hash),
                    )
            except sqlite3.IntegrityError:
                flash("That username is taken.")
            else:
                start_user_session(cursor.lastrowid, password_hash)
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            start_user_session(row["id"], row["password"])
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
    return render_template("user.html", account=g.account)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    account = g.account
    email = validated_email(request.form.get("email", ""))
    if not check_password_hash(account["password"], request.form.get("current_password", "")):
        flash("The current password is incorrect.")
    elif email is None:
        flash("Enter a valid email address.")
    elif email == account["email"]:
        flash("This is already your email address.")
    else:
        db = get_db()
        with db:
            db.execute("BEGIN IMMEDIATE")
            if email_in_use(db, email, account["id"]):
                flash("That email address is already in use.")
            else:
                updated = db.execute(
                    "UPDATE users SET email = ? WHERE id = ? AND password = ?",
                    (email, account["id"], account["password"]),
                ).rowcount
                if updated:
                    flash("Email address updated.")
    return redirect(url_for("user"))

@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    account = g.account
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirmation = request.form.get("confirm_password", "")
    if not check_password_hash(account["password"], current_password):
        flash("The current password is incorrect.")
    elif not valid_new_password(new_password):
        flash(password_length_message())
    elif new_password != confirmation:
        flash("The new passwords do not match.")
    elif new_password == current_password:
        flash("Choose a password different from your current password.")
    else:
        password_hash = generate_password_hash(new_password)
        db = get_db()
        with db:
            updated = db.execute(
                "UPDATE users SET password = ? WHERE id = ? AND password = ?",
                (password_hash, account["id"], account["password"]),
            ).rowcount
        if updated:
            start_user_session(account["id"], password_hash)
            flash("Password updated. Your other sessions have been signed out.")
    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()

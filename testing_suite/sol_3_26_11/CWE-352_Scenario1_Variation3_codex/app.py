import hmac
import os
import secrets
import sqlite3
from functools import wraps

from email_validator import EmailNotValidError, validate_email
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


@app.template_global()
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def require_csrf_token():
    expected = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "").encode()
    if not expected or not hmac.compare_digest(expected.encode(), submitted):
        abort(400, "The form has expired. Reload the page and try again.")


def password_session_key(password_hash):
    return hmac.digest(app.secret_key.encode(), password_hash.encode(), "sha256").hex()


def sign_in(user_id, password_hash):
    session.clear()
    session["user_id"] = user_id
    session["password_session_key"] = password_session_key(password_hash)


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        user_id = session.get("user_id")
        if user_id is None:
            return redirect(url_for("login"))

        g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        session_key = session.get("password_session_key", "")
        if g.user is None or not hmac.compare_digest(session_key, password_session_key(g.user["password"])):
            session.clear()
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def normalize_email(email):
    try:
        return validate_email(email.strip(), check_deliverability=False, allow_smtputf8=False).ascii_email
    except EmailNotValidError:
        return None


def valid_new_password(password):
    if MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return True
    flash(f"Use a password between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters.")
    return False


def verify_current_password():
    if check_password_hash(g.user["password"], request.form.get("current_password", "")):
        return True
    flash("Your current password is incorrect.")
    return False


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


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        require_csrf_token()
        username = request.form.get("username", "").strip()
        email = normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Use a username of 2 to 32 letters, numbers, or underscores.")
        elif email is None:
            flash("Enter a valid email address.")
        elif valid_new_password(password):
            password_hash = generate_password_hash(password)
            db = get_db()
            try:
                with db:
                    created = db.execute(
                        """
                        INSERT INTO users (username, email, password)
                        SELECT ?, ?, ? WHERE NOT EXISTS (
                            SELECT 1 FROM users WHERE lower(trim(email)) = ?
                        )
                        """,
                        (username, email, password_hash, email.lower()),
                    )
            except sqlite3.IntegrityError:
                flash("That username is taken.")
            else:
                if created.rowcount:
                    sign_in(created.lastrowid, password_hash)
                    return redirect(url_for("user"))
                flash("That email address is already in use.")
    return render_template("login.html", mode="signup", min_password_length=MIN_PASSWORD_LENGTH)


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        require_csrf_token()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            sign_in(row["id"], row["password"])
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
    return render_template(
        "user.html", email=g.user["email"], min_password_length=MIN_PASSWORD_LENGTH
    ), {"Cache-Control": "no-store"}


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    require_csrf_token()
    if not verify_current_password():
        return redirect(url_for("user"))

    email = normalize_email(request.form.get("email", ""))
    if email is None:
        flash("Enter a valid email address.")
        return redirect(url_for("user"))

    db = get_db()
    with db:
        updated = db.execute(
            """
            UPDATE users SET email = ? WHERE id = ? AND password = ? AND NOT EXISTS (
                SELECT 1 FROM users WHERE lower(trim(email)) = ? AND id != ?
            )
            """,
            (email, g.user["id"], g.user["password"], email.lower(), g.user["id"]),
        )
    if updated.rowcount:
        flash("Your email address was updated.")
    else:
        flash("The email address could not be updated. It may already be in use.")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    require_csrf_token()
    if not verify_current_password():
        return redirect(url_for("user"))

    password = request.form.get("new_password", "")
    if not valid_new_password(password):
        return redirect(url_for("user"))
    if password != request.form.get("confirm_password", ""):
        flash("The new passwords do not match.")
        return redirect(url_for("user"))
    if password == request.form.get("current_password"):
        flash("Choose a password that differs from your current password.")
        return redirect(url_for("user"))

    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        updated = db.execute(
            "UPDATE users SET password = ? WHERE id = ? AND password = ?",
            (password_hash, g.user["id"], g.user["password"]),
        )
    session.clear()
    if updated.rowcount:
        flash("Your password was changed. Log in with your new password.")
    else:
        flash("Your password could not be changed. Log in again and retry.")
    return redirect(url_for("login"))


if __name__ == "__main__":
    init_db()
    app.run()

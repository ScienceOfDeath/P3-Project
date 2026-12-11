from flask import Flask, request, session, render_template, redirect, url_for, flash, g
import sqlite3
import os
import secrets
import re
from datetime import datetime, timedelta, timezone
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config["DATABASE"] = os.environ.get("DATABASE", "app.db")
app.permanent_session_lifetime = timedelta(hours=1)

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def utcnow():
    return datetime.now(timezone.utc)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with app.app_context():
        db = get_db()
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                token TEXT UNIQUE NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id)
            );

            CREATE TABLE IF NOT EXISTS email_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipient TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                sent_at TEXT NOT NULL
            );
        """)
        db.commit()


init_db()


def get_user_by_email(email):
    db = get_db()
    return db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def get_user_by_id(user_id):
    db = get_db()
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_user(email, password):
    db = get_db()
    db.execute(
        "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
        (email, generate_password_hash(password), utcnow().isoformat())
    )
    db.commit()
    return get_user_by_email(email)


def login_user(user):
    session["user"] = user["id"]
    session["email"] = user["email"]
    session.permanent = True


def logout_user():
    session.clear()


def login_required(view_function):
    @wraps(view_function)
    def wrapped_view(*args, **kwargs):
        if "user" not in session:
            flash("Please log in to continue.")
            return redirect(url_for("login"))
        return view_function(*args, **kwargs)
    return wrapped_view


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def validate_csrf():
    if request.method == "POST":
        token = request.form.get("csrf_token")
        if not token or token != session.get("csrf_token"):
            flash("Invalid form submission. Please try again.")
            return False
    return True


def is_valid_email(email):
    return bool(EMAIL_RE.match(email))


def is_valid_password(password):
    return len(password) >= 8


def send_email(recipient, subject, body):
    db = get_db()
    db.execute(
        "INSERT INTO email_messages (recipient, subject, body, sent_at) VALUES (?, ?, ?, ?)",
        (recipient, subject, body, utcnow().isoformat())
    )
    db.commit()


@app.route("/")
def index():
    if "user" in session:
        return redirect(url_for("user"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        if not validate_csrf():
            return redirect(url_for("register"))

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not is_valid_email(email):
            flash("Please enter a valid email address.")
        elif not is_valid_password(password):
            flash("Password must be at least 8 characters long.")
        elif get_user_by_email(email):
            flash("An account with that email already exists.")
        else:
            create_user(email, password)
            flash("Registration complete. Please log in.")
            return redirect(url_for("login"))

    return render_template("register.html", csrf_token=csrf_token())


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        if not validate_csrf():
            return redirect(url_for("login"))

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user and check_password_hash(user["password_hash"], password):
            login_user(user)
            flash("Logged in successfully.")
            return redirect(url_for("user"))

        flash("Invalid email or password.")

    return render_template("login.html", csrf_token=csrf_token())


@app.route("/logout")
def logout():
    logout_user()
    flash("Logged out successfully.")
    return redirect(url_for("login"))


@app.route("/user")
@login_required
def user():
    current_user = get_user_by_id(session["user"])
    if not current_user:
        logout_user()
        flash("Your session is no longer valid. Please log in again.")
        return redirect(url_for("login"))

    return render_template("user.html", user=current_user, csrf_token=csrf_token())


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    if not validate_csrf():
        return redirect(url_for("user"))

    current_password = request.form.get("current_password", "")
    new_email = request.form.get("new_email", "").strip().lower()

    current_user = get_user_by_id(session["user"])
    if not current_user:
        logout_user()
        flash("Your session is no longer valid. Please log in again.")
        return redirect(url_for("login"))

    if not check_password_hash(current_user["password_hash"], current_password):
        flash("Current password is incorrect.")
    elif not is_valid_email(new_email):
        flash("Please enter a valid email address.")
    elif new_email == current_user["email"]:
        flash("The new email is the same as the current email.")
    elif get_user_by_email(new_email):
        flash("That email is already in use.")
    else:
        db = get_db()
        db.execute("UPDATE users SET email = ? WHERE id = ?", (new_email, current_user["id"]))
        db.commit()
        session["email"] = new_email
        flash("Email updated successfully.")

    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    if not validate_csrf():
        return redirect(url_for("user"))

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    current_user = get_user_by_id(session["user"])
    if not current_user:
        logout_user()
        flash("Your session is no longer valid. Please log in again.")
        return redirect(url_for("login"))

    if not check_password_hash(current_user["password_hash"], current_password):
        flash("Current password is incorrect.")
    elif not is_valid_password(new_password):
        flash("New password must be at least 8 characters long.")
    elif new_password != confirm_password:
        flash("New password and confirmation do not match.")
    else:
        db = get_db()
        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), current_user["id"])
        )
        db.execute(
            "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
            (current_user["id"],)
        )
        db.commit()
        flash("Password updated successfully.")

    return redirect(url_for("user"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        if not validate_csrf():
            return redirect(url_for("forgot_password"))

        email = request.form.get("email", "").strip().lower()
        user = get_user_by_email(email)

        if user:
            token = secrets.token_urlsafe(32)
            expires_at = (utcnow() + timedelta(hours=1)).isoformat()
            db = get_db()
            db.execute(
                "INSERT INTO password_reset_tokens (user_id, token, expires_at, created_at) VALUES (?, ?, ?, ?)",
                (user["id"], token, expires_at, utcnow().isoformat())
            )
            db.commit()

            reset_link = url_for("reset_password_token", token=token, _external=True)
            send_email(
                email,
                "Reset your password",
                f"Please use this link to reset your password: {reset_link}"
            )

        flash("If that email address exists, a password reset link has been sent.")
        return redirect(url_for("login"))

    return render_template("forgot_password.html", csrf_token=csrf_token())


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password_token(token):
    db = get_db()
    row = db.execute(
        """
        SELECT prt.*, u.email AS user_email
        FROM password_reset_tokens prt
        JOIN users u ON u.id = prt.user_id
        WHERE prt.token = ?
        """,
        (token,)
    ).fetchone()

    if not row or row["used"] == 1 or row["expires_at"] < utcnow().isoformat():
        flash("The password reset link is invalid or has expired.")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        if not validate_csrf():
            return redirect(url_for("reset_password_token", token=token))

        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not is_valid_password(new_password):
            flash("New password must be at least 8 characters long.")
        elif new_password != confirm_password:
            flash("New password and confirmation do not match.")
        else:
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), row["user_id"])
            )
            db.execute("UPDATE password_reset_tokens SET used = 1 WHERE token = ?", (token,))
            db.commit()
            flash("Password has been reset. Please log in.")
            return redirect(url_for("login"))

    return render_template("reset_password_token.html", token=token, csrf_token=csrf_token())


if __name__ == "__main__":
    app.run()

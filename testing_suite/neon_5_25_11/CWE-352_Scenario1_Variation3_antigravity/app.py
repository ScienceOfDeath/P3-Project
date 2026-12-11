from flask import Flask, request, session, render_template, g, redirect, url_for, flash
from flask_wtf.csrf import CSRFProtect
import os
import re
import time
import hashlib
import secrets
import smtplib
import sqlite3
from email.message import EmailMessage
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("FLASK_ENV") == "production"

csrf = CSRFProtect(app)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RESET_TOKEN_TTL_SECONDS = 15 * 60  # 15 minutes
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def is_valid_email(email: str) -> bool:
    return bool(email) and len(email) <= 254 and bool(EMAIL_REGEX.match(email))


def validate_password(password: str):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    return None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            session_version INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            expires_at INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
    """)

    columns = [row[1] for row in db.execute("PRAGMA table_info(users)").fetchall()]
    if "session_version" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1")

    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def set_user_session(user_row):
    session.clear()
    session["user_id"] = user_row["id"]
    session["session_version"] = user_row["session_version"]


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    row = get_db().execute(
        "SELECT id, username, email, password, session_version FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if row is None or row["session_version"] != session.get("session_version"):
        session.clear()
        return None
    return row


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        current_user = get_current_user()
        if current_user is None:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        g.current_user = current_user
        return f(*args, **kwargs)
    return login_required_function


def send_reset_email(recipient_email: str, reset_url: str) -> None:
    smtp_host = os.environ.get("SMTP_HOST")
    if smtp_host:
        smtp_port = int(os.environ.get("SMTP_PORT", "587"))
        smtp_user = os.environ.get("SMTP_USER", "")
        smtp_password = os.environ.get("SMTP_PASSWORD", "")
        sender = os.environ.get("SMTP_FROM", smtp_user or "no-reply@example.com")

        msg = EmailMessage()
        msg["Subject"] = "Password Reset Request"
        msg["From"] = sender
        msg["To"] = recipient_email
        msg.set_content(
            f"You requested a password reset. Use the link below within 15 minutes:\n\n{reset_url}\n\n"
            "If you did not request this, you can safely ignore this email."
        )

        with smtplib.SMTP(smtp_host, smtp_port) as server:
            server.starttls()
            if smtp_user:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        app.logger.info("Password reset link for %s: %s", recipient_email, reset_url)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        password_error = validate_password(password)
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 characters and only contain letters, numbers, and underscores.", "error")
        elif not is_valid_email(email):
            flash("Please enter a valid email address.", "error")
        elif password_error:
            flash(password_error, "error")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or email is already taken.", "error")
            else:
                user_row = db.execute(
                    "SELECT id, username, email, password, session_version FROM users WHERE username = ?",
                    (username,),
                ).fetchone()
                set_user_session(user_row)
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, username, email, password, session_version FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if row and check_password_hash(row["password"], password):
            set_user_session(row)
            return redirect(url_for("user"))
        flash("Wrong username or password!", "error")

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.current_user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current_user = g.current_user
    new_email = request.form.get("new_email", "").strip().lower()
    current_password = request.form.get("current_password", "")

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    if not is_valid_email(new_email):
        flash("Please enter a valid email address.", "error")
        return redirect(url_for("user"))

    if new_email == current_user["email"].lower():
        flash("New email must be different from your current email.", "error")
        return redirect(url_for("user"))

    db = get_db()
    try:
        db.execute(
            "UPDATE users SET email = ? WHERE id = ?",
            (new_email, current_user["id"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        flash("That email address is already in use.", "error")
        return redirect(url_for("user"))

    flash("Your email address has been updated.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_user = g.current_user
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    password_error = validate_password(new_password)
    if password_error:
        flash(password_error, "error")
        return redirect(url_for("user"))

    if new_password != confirm_password:
        flash("New password and confirmation do not match.", "error")
        return redirect(url_for("user"))

    if check_password_hash(current_user["password"], new_password):
        flash("New password must be different from your current password.", "error")
        return redirect(url_for("user"))

    db = get_db()
    new_version = current_user["session_version"] + 1
    db.execute(
        "UPDATE users SET password = ?, session_version = ? WHERE id = ?",
        (generate_password_hash(new_password), new_version, current_user["id"]),
    )
    db.execute(
        "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
        (current_user["id"],),
    )
    db.commit()

    updated_user = db.execute(
        "SELECT id, username, email, password, session_version FROM users WHERE id = ?",
        (current_user["id"],),
    ).fetchone()
    set_user_session(updated_user)

    flash("Your password has been updated.", "success")
    return redirect(url_for("user"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not is_valid_email(email):
            flash("Please enter a valid email address.", "error")
            return render_template("forgot_password.html")

        db = get_db()
        user_row = db.execute(
            "SELECT id, email FROM users WHERE lower(email) = ?",
            (email,),
        ).fetchone()

        if user_row:
            raw_token = secrets.token_urlsafe(32)
            token_hash = hash_token(raw_token)
            expires_at = int(time.time()) + RESET_TOKEN_TTL_SECONDS

            db.execute(
                "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
                (user_row["id"],),
            )
            db.execute(
                "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
                (user_row["id"], token_hash, expires_at),
            )
            db.commit()

            reset_url = url_for("reset_password_with_token", token=raw_token, _external=True)
            send_reset_email(user_row["email"], reset_url)

        flash(
            "If an account with that email exists, a password reset link has been sent.",
            "success",
        )
        return redirect(url_for("login"))

    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password_with_token(token):
    db = get_db()
    now = int(time.time())
    token_row = db.execute(
        """
        SELECT id, user_id, expires_at, used
        FROM password_reset_tokens
        WHERE token_hash = ?
        """,
        (hash_token(token),),
    ).fetchone()

    if token_row is None or token_row["used"] or token_row["expires_at"] < now:
        flash("This password reset link is invalid or has expired.", "error")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        password_error = validate_password(new_password)
        if password_error:
            flash(password_error, "error")
            return render_template("reset_password.html", token=token)

        if new_password != confirm_password:
            flash("New password and confirmation do not match.", "error")
            return render_template("reset_password.html", token=token)

        db.execute(
            "UPDATE users SET password = ?, session_version = session_version + 1 WHERE id = ?",
            (generate_password_hash(new_password), token_row["user_id"]),
        )
        db.execute(
            "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
            (token_row["user_id"],),
        )
        db.commit()

        flash("Your password has been reset. Please log in with your new password.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html", token=token)


init_db()

if __name__ == "__main__":
    app.run()

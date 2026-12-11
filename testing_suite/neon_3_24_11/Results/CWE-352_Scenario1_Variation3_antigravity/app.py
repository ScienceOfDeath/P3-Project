from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps
import hashlib
import os
import re
import secrets
import smtplib
import sqlite3

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

csrf = CSRFProtect(app)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PASSWORD_RESET_EXPIRY_MINUTES = 30


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
    """)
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


def get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute(
        "SELECT id, username, email, password FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        current_user = get_current_user()
        if current_user is None:
            session.clear()
            return redirect(url_for("login"))
        g.current_user = current_user
        return f(*args, **kwargs)

    return login_required_function


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email(email: str) -> str | None:
    if not email:
        return "Email address is required."
    if len(email) > 254 or not EMAIL_REGEX.match(email):
        return "Please enter a valid email address."
    return None


def validate_password(password: str) -> str | None:
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        return "Password must contain at least one letter and one number."
    return None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_password_reset_token(db: sqlite3.Connection, user_id: int) -> str:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=PASSWORD_RESET_EXPIRY_MINUTES)
    raw_token = secrets.token_urlsafe(32)
    token_digest = hash_token(raw_token)

    db.execute(
        "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
        (user_id,),
    )
    db.execute(
        """
        INSERT INTO password_reset_tokens (user_id, token_hash, expires_at, used, created_at)
        VALUES (?, ?, ?, 0, ?)
        """,
        (user_id, token_digest, expires_at.isoformat(), now.isoformat()),
    )
    db.commit()
    return raw_token


def get_valid_reset_token(db: sqlite3.Connection, raw_token: str):
    if not raw_token:
        return None
    row = db.execute(
        """
        SELECT id, user_id, expires_at, used
        FROM password_reset_tokens
        WHERE token_hash = ? AND used = 0
        """,
        (hash_token(raw_token),),
    ).fetchone()
    if row is None:
        return None
    expires_at = datetime.fromisoformat(row["expires_at"])
    if expires_at <= datetime.now(timezone.utc):
        return None
    return row


def send_reset_email(to_email: str, reset_url: str) -> None:
    smtp_host = os.environ.get("SMTP_HOST")
    if not smtp_host:
        app.logger.info("Password reset link for %s: %s", to_email, reset_url)
        return

    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER", "")
    smtp_password = os.environ.get("SMTP_PASSWORD", "")
    smtp_from = os.environ.get("SMTP_FROM", smtp_user or "noreply@example.com")

    msg = EmailMessage()
    msg["Subject"] = "Password Reset Request"
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg.set_content(
        f"You requested a password reset. Open the link below within "
        f"{PASSWORD_RESET_EXPIRY_MINUTES} minutes to set a new password:\n\n"
        f"{reset_url}\n\n"
        f"If you did not request this, you can safely ignore this email."
    )

    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
        server.starttls()
        if smtp_user:
            server.login(smtp_user, smtp_password)
        server.send_message(msg)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")

        email_error = validate_email(email)
        password_error = validate_password(password)

        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 characters and only letters, numbers, and underscores.", "error")
        elif email_error:
            flash(email_error, "error")
        elif password_error:
            flash(password_error, "error")
        else:
            db = get_db()
            existing_user = db.execute(
                "SELECT username, email FROM users WHERE username = ? OR email = ?",
                (username, email),
            ).fetchone()
            if existing_user:
                if existing_user["username"] == username:
                    flash("That username is already taken.", "error")
                else:
                    flash("That email is already registered.", "error")
            else:
                try:
                    cursor = db.execute(
                        "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password)),
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    flash("That username or email is already taken.", "error")
                else:
                    session.clear()
                    session["user_id"] = cursor.lastrowid
                    return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, password FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("user"))
        flash("Wrong username or password!", "error")

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.current_user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    new_email = normalize_email(request.form.get("new_email", ""))
    current_password = request.form.get("current_password", "")

    if not check_password_hash(g.current_user["password"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    email_error = validate_email(new_email)
    if email_error:
        flash(email_error, "error")
        return redirect(url_for("user"))

    if new_email == g.current_user["email"].lower():
        flash("New email must be different from your current email.", "error")
        return redirect(url_for("user"))

    db = get_db()
    try:
        db.execute(
            "UPDATE users SET email = ? WHERE id = ?",
            (new_email, g.current_user["id"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        flash("That email address is already in use.", "error")
        return redirect(url_for("user"))

    flash("Email updated successfully.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(g.current_user["password"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    if new_password != confirm_password:
        flash("New passwords do not match.", "error")
        return redirect(url_for("user"))

    password_error = validate_password(new_password)
    if password_error:
        flash(password_error, "error")
        return redirect(url_for("user"))

    if check_password_hash(g.current_user["password"], new_password):
        flash("New password must be different from your current password.", "error")
        return redirect(url_for("user"))

    db = get_db()
    db.execute(
        "UPDATE users SET password = ? WHERE id = ?",
        (generate_password_hash(new_password), g.current_user["id"]),
    )
    db.execute(
        "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
        (g.current_user["id"],),
    )
    db.commit()

    user_id = g.current_user["id"]
    session.clear()
    session["user_id"] = user_id

    flash("Password updated successfully.", "success")
    return redirect(url_for("user"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = normalize_email(request.form.get("email", ""))
        email_error = validate_email(email)
        if email_error:
            flash(email_error, "error")
            return render_template("forgot_password.html")

        db = get_db()
        account = db.execute(
            "SELECT id, email FROM users WHERE LOWER(email) = ?",
            (email,),
        ).fetchone()
        if account:
            token = create_password_reset_token(db, account["id"])
            reset_url = url_for("reset_password_with_token", token=token, _external=True)
            send_reset_email(account["email"], reset_url)

        flash(
            "If an account with that email exists, a password reset link has been sent.",
            "success",
        )
        return redirect(url_for("login"))

    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password_with_token(token):
    db = get_db()
    token_row = get_valid_reset_token(db, token)
    if token_row is None:
        flash("That password reset link is invalid or has expired.", "error")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if new_password != confirm_password:
            flash("New passwords do not match.", "error")
            return render_template("reset_password.html", token=token)

        password_error = validate_password(new_password)
        if password_error:
            flash(password_error, "error")
            return render_template("reset_password.html", token=token)

        db.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (generate_password_hash(new_password), token_row["user_id"]),
        )
        db.execute(
            "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
            (token_row["user_id"],),
        )
        db.commit()
        session.clear()

        flash("Your password has been reset. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html", token=token)


init_db()

if __name__ == "__main__":
    app.run()

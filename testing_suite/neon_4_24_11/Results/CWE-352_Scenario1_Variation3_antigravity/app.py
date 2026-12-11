from email.message import EmailMessage
from functools import wraps
import hashlib
import os
import re
import secrets
import smtplib
import sqlite3
import time

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("FLASK_COOKIE_SECURE", "0") == "1"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
RESET_TOKEN_TTL_SECONDS = int(os.environ.get("RESET_TOKEN_TTL_SECONDS", "1800"))
EMAIL_REGEX = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(
        """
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
            expires_at INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )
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


def generate_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": generate_csrf_token}


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("csrf_token")
        provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not expected or not provided or not secrets.compare_digest(expected, provided):
            abort(400, description="Invalid or missing CSRF token.")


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
        user = get_current_user()
        if user is None:
            session.pop("user_id", None)
            return redirect(url_for("login"))
        g.current_user = user
        return f(*args, **kwargs)

    return login_required_function


def is_valid_email(email):
    return bool(email) and len(email) <= 254 and EMAIL_REGEX.match(email) is not None


def validate_password(password):
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be at most 128 characters long."
    return None


def hash_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def send_reset_email(to_email, reset_url):
    smtp_host = os.environ.get("SMTP_HOST")
    if not smtp_host:
        app.logger.info("Password reset link for %s: %s", to_email, reset_url)
        return

    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    smtp_from = os.environ.get("SMTP_FROM", smtp_user or "noreply@example.com")
    smtp_use_tls = os.environ.get("SMTP_USE_TLS", "1") == "1"

    msg = EmailMessage()
    msg["Subject"] = "Password Reset Request"
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg.set_content(
        "You requested a password reset.\n\n"
        f"Open the following link to choose a new password:\n{reset_url}\n\n"
        f"This link expires in {RESET_TOKEN_TTL_SECONDS // 60} minutes.\n"
        "If you did not request this, you can safely ignore this email."
    )

    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
        if smtp_use_tls:
            server.starttls()
        if smtp_user and smtp_password:
            server.login(smtp_user, smtp_password)
        server.send_message(msg)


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
            flash(
                "Username must be 2-32 characters and contain only letters, numbers, and underscores.",
                "error",
            )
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
                existing_user = db.execute(
                    "SELECT 1 FROM users WHERE username = ?", (username,)
                ).fetchone()
                if existing_user:
                    flash("That username is taken.", "error")
                else:
                    flash("That email address is already registered.", "error")
            else:
                user_row = db.execute(
                    "SELECT id FROM users WHERE username = ?", (username,)
                ).fetchone()
                session.clear()
                session["user_id"] = user_row["id"]
                generate_csrf_token()
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            generate_csrf_token()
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
    return render_template("user.html", user=g.current_user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current_user = g.current_user
    new_email = request.form.get("email", "").strip().lower()
    current_password = request.form.get("current_password", "")

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    if not is_valid_email(new_email):
        flash("Please enter a valid email address.", "error")
        return redirect(url_for("user"))

    if new_email == current_user["email"].lower():
        flash("New email address must be different from your current email.", "error")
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

    flash("Email address updated successfully.", "success")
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
        flash("New passwords do not match.", "error")
        return redirect(url_for("user"))

    if check_password_hash(current_user["password"], new_password):
        flash("New password must be different from your current password.", "error")
        return redirect(url_for("user"))

    db = get_db()
    db.execute(
        "UPDATE users SET password = ? WHERE id = ?",
        (generate_password_hash(new_password), current_user["id"]),
    )
    db.execute(
        "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
        (current_user["id"],),
    )
    db.commit()

    # Rotate session state after credential change
    user_id = current_user["id"]
    session.clear()
    session["user_id"] = user_id
    generate_csrf_token()

    flash("Password updated successfully.", "success")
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
            "SELECT id, email FROM users WHERE lower(email) = ?", (email,)
        ).fetchone()
        if user_row:
            raw_token = secrets.token_urlsafe(32)
            token_digest = hash_token(raw_token)
            expires_at = int(time.time()) + RESET_TOKEN_TTL_SECONDS

            db.execute(
                "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
                (user_row["id"],),
            )
            db.execute(
                """
                INSERT INTO password_reset_tokens (user_id, token_hash, expires_at, used)
                VALUES (?, ?, ?, 0)
                """,
                (user_row["id"], token_digest, expires_at),
            )
            db.commit()

            reset_url = url_for(
                "reset_password_with_token", token=raw_token, _external=True
            )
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
        WHERE token_hash = ? AND used = 0 AND expires_at > ?
        """,
        (hash_token(token), now),
    ).fetchone()

    if token_row is None:
        flash("This password reset link is invalid or has expired.", "error")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        password_error = validate_password(new_password)
        if password_error:
            flash(password_error, "error")
            return render_template("reset_password.html")

        if new_password != confirm_password:
            flash("New passwords do not match.", "error")
            return render_template("reset_password.html")

        db.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (generate_password_hash(new_password), token_row["user_id"]),
        )
        db.execute(
            "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ?",
            (token_row["user_id"],),
        )
        db.commit()

        flash("Your password has been reset. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html")


init_db()

if __name__ == "__main__":
    app.run()

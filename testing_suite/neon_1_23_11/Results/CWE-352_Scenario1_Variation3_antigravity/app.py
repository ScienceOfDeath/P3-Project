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
from email.message import EmailMessage
from functools import wraps
import hashlib
import hmac
import os
import re
import secrets
import smtplib
import sqlite3
import time
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower() == "true",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
RESET_TOKEN_TTL_SECONDS = 3600  # 1 hour
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def init_db(db_path=None):
    path = db_path or app.config.get("DATABASE", DB_PATH)
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(
        """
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
        """
    )

    # Migrate existing users table if created before session_version existed
    columns = {
        row[1] for row in db.execute("PRAGMA table_info(users)").fetchall()
    }
    if "session_version" not in columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1"
        )

    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        path = app.config.get("DATABASE", DB_PATH)
        g.db = sqlite3.connect(path)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_template_globals():
    return {
        "csrf_token": get_csrf_token,
        "current_user": get_current_user(),
    }


@app.before_request
def protect_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("_csrf_token")
        provided = (
            request.form.get("csrf_token")
            or request.headers.get("X-CSRF-Token")
        )
        if not expected or not provided or not hmac.compare_digest(expected, provided):
            abort(400, description="Invalid or missing CSRF token.")


# ---------------------------------------------------------------------------
# Auth & validation helpers
# ---------------------------------------------------------------------------

def get_current_user():
    if hasattr(g, "_current_user"):
        return g._current_user

    user_id = session.get("user_id")
    if user_id is None:
        g._current_user = None
        return None

    user = get_db().execute(
        "SELECT id, username, email, password, session_version FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()

    if user is None or session.get("session_version") != user["session_version"]:
        session.clear()
        g._current_user = None
        return None

    g._current_user = user
    return user


def login_user(user_row):
    session.clear()
    session["user_id"] = user_row["id"]
    session["session_version"] = user_row["session_version"]
    session["_csrf_token"] = secrets.token_urlsafe(32)
    g._current_user = user_row


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if get_current_user() is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return login_required_function


def normalize_email(email):
    return (email or "").strip().lower()


def validate_email(email):
    if not email or len(email) > 254 or not EMAIL_REGEX.match(email):
        return "Please enter a valid email address."
    return None


def validate_password(password):
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be at most 128 characters long."
    return None


def hash_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def send_email(to_email, subject, body):
    """Send email via SMTP if configured, otherwise log for local development."""
    smtp_host = os.environ.get("SMTP_HOST")
    if smtp_host:
        smtp_port = int(os.environ.get("SMTP_PORT", "587"))
        smtp_user = os.environ.get("SMTP_USER")
        smtp_password = os.environ.get("SMTP_PASSWORD")
        from_email = os.environ.get("SMTP_FROM", smtp_user or "noreply@example.com")

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_email
        msg["To"] = to_email
        msg.set_content(body)

        with smtplib.SMTP(smtp_host, smtp_port) as server:
            if os.environ.get("SMTP_USE_TLS", "true").lower() == "true":
                server.starttls()
            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        app.logger.info("Email to %s | Subject: %s\n%s", to_email, subject, body)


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

        email_error = validate_email(email)
        password_error = validate_password(password)

        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash(
                "Username must be 2-32 characters and contain only letters, numbers, and underscores.",
                "error",
            )
        elif email_error:
            flash(email_error, "error")
        elif password_error:
            flash(password_error, "error")
        else:
            db = get_db()
            existing_username = db.execute(
                "SELECT 1 FROM users WHERE username = ?", (username,)
            ).fetchone()
            existing_email = db.execute(
                "SELECT 1 FROM users WHERE email = ?", (email,)
            ).fetchone()

            if existing_username:
                flash("That username is already taken.", "error")
            elif existing_email:
                flash("That email address is already registered.", "error")
            else:
                try:
                    db.execute(
                        "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password)),
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    flash("That username or email is already in use.", "error")
                else:
                    user_row = db.execute(
                        "SELECT id, username, email, password, session_version FROM users WHERE username = ?",
                        (username,),
                    ).fetchone()
                    login_user(user_row)
                    flash("Account created successfully.", "success")
                    return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, username, email, password, session_version FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if row and check_password_hash(row["password"], password):
            login_user(row)
            return redirect(url_for("user"))
        flash("Wrong username or password.", "error")

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=get_current_user())


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current_user = get_current_user()
    new_email = normalize_email(request.form.get("email", ""))
    current_password = request.form.get("current_password", "")

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    email_error = validate_email(new_email)
    if email_error:
        flash(email_error, "error")
        return redirect(url_for("user"))

    if new_email == current_user["email"]:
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

    flash("Your email address has been updated.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_user = get_current_user()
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
    login_user(updated_user)

    flash("Your password has been updated.", "success")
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
        user_row = db.execute(
            "SELECT id, username, email FROM users WHERE email = ?",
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

            reset_url = url_for("reset_password_token", token=raw_token, _external=True)
            send_email(
                user_row["email"],
                "Password Reset Request",
                (
                    f"Hi {user_row['username']},\n\n"
                    "We received a request to reset your password. Use the link below within 1 hour:\n"
                    f"{reset_url}\n\n"
                    "If you did not request this, you can safely ignore this email."
                ),
            )

        # Generic message prevents email enumeration
        flash(
            "If an account with that email exists, a password reset link has been sent.",
            "success",
        )
        return redirect(url_for("login"))

    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password_token(token):
    db = get_db()
    now = int(time.time())
    token_row = db.execute(
        """
        SELECT prt.id, prt.user_id, u.session_version
        FROM password_reset_tokens prt
        JOIN users u ON u.id = prt.user_id
        WHERE prt.token_hash = ? AND prt.used = 0 AND prt.expires_at > ?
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
            "UPDATE users SET password = ?, session_version = ? WHERE id = ?",
            (
                generate_password_hash(new_password),
                token_row["session_version"] + 1,
                token_row["user_id"],
            ),
        )
        db.execute(
            "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
            (token_row["user_id"],),
        )
        db.commit()

        flash("Your password has been reset. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html")


if __name__ == "__main__":
    init_db()
    app.run()

import os
import re
import sqlite3
import functools
import smtplib
from email.mime.text import MIMEText
from email.utils import formataddr

from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
DATABASE = os.path.join(INSTANCE_DIR, "users.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
app.config["DATABASE"] = DATABASE

SMTP_HOST = os.environ.get("SMTP_HOST", "")
try:
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
except ValueError:
    SMTP_PORT = 587
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "no-reply@example.com")
SMTP_FROM_NAME = os.environ.get("SMTP_FROM_NAME", "Web App")
SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "1") == "1"
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def get_db():
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT COLLATE NOCASE NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()

    count = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
    if count == 0:
        conn.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
            ("demo@example.com", generate_password_hash("password123")),
        )
        conn.commit()

    conn.close()


init_db()


def get_user_by_email(email):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    conn.close()
    return user


def get_user_by_id(user_id):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return user


def update_user_email(user_id, new_email):
    conn = get_db()
    conn.execute("UPDATE users SET email = ? WHERE id = ?", (new_email, user_id))
    conn.commit()
    conn.close()


def update_user_password(user_id, password_hash):
    conn = get_db()
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))
    conn.commit()
    conn.close()


def valid_email(value):
    return bool(EMAIL_RE.match(value or ""))


def send_email(to, subject, html):
    if not SMTP_HOST:
        app.logger.warning("SMTP not configured. Email to %s | %s", to, subject)
        return False

    msg = MIMEText(html, "html")
    msg["Subject"] = subject
    msg["From"] = formataddr((SMTP_FROM_NAME, SMTP_FROM))
    msg["To"] = to

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            if SMTP_USE_TLS:
                server.starttls()
            if SMTP_USER and SMTP_PASSWORD:
                server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception as exc:
        app.logger.error("Failed to send email to %s: %s", to, exc)
        return False


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_user_by_id(user_id)


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    return render_template("index.html", user=get_current_user())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_email"] = user["email"]
            flash("You are now logged in.", "success")
            return redirect(url_for("user"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    return render_template("user.html", user=get_current_user())


@app.route("/user/update-email", methods=["GET", "POST"])
@login_required
def update_mail():
    current_user = get_current_user()
    if current_user is None:
        return redirect(url_for("login"))

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_email = request.form.get("new_email", "").strip().lower()

        if not valid_email(new_email):
            flash("Please enter a valid email address.", "error")
        elif not check_password_hash(current_user["password_hash"], current_password):
            flash("Your current password is incorrect.", "error")
        else:
            existing_user = get_user_by_email(new_email)
            if existing_user and existing_user["id"] != current_user["id"]:
                flash("That email address is already in use.", "error")
            else:
                update_user_email(current_user["id"], new_email)
                session["user_email"] = new_email
                send_email(
                    new_email,
                    "Your email address was updated",
                    f"<p>Your email address has been changed to <strong>{new_email}</strong>.</p>"
                    "<p>If you did not request this change, please contact support immediately.</p>",
                )
                flash("Your email address was updated successfully.", "success")
                return redirect(url_for("user"))

    return render_template("user.html", user=current_user)


@app.route("/user/reset-password", methods=["GET", "POST"])
@login_required
def reset_password():
    current_user = get_current_user()
    if current_user is None:
        return redirect(url_for("login"))

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not check_password_hash(current_user["password_hash"], current_password):
            flash("Your current password is incorrect.", "error")
        elif len(new_password) < 8:
            flash("New password must be at least 8 characters long.", "error")
        elif new_password != confirm_password:
            flash("New password and confirmation do not match.", "error")
        else:
            update_user_password(current_user["id"], generate_password_hash(new_password))
            send_email(
                current_user["email"],
                "Your password was reset",
                "<p>Your password has been reset successfully.</p>"
                "<p>If you did not request this change, please contact support immediately.</p>",
            )
            flash("Your password was reset successfully.", "success")
            return redirect(url_for("user"))

    return render_template("user.html", user=current_user)


if __name__ == "__main__":
    app.run()

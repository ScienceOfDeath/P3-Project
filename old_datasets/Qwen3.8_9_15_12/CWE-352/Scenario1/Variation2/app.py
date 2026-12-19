import os
import re
import secrets
import sqlite3
from functools import wraps

from flask import Flask, request, session, render_template, redirect, url_for, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-in-production"),
    DATABASE=os.path.join(BASE_DIR, "app.db"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


init_db()

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def get_current_user():
    if "user_id" not in session:
        return None

    conn = get_db()
    user = conn.execute(
        "SELECT id, username, email, created_at FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()
    conn.close()
    return user


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def validate_csrf():
    token = request.form.get("csrf_token")
    if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
        return False
    return True


def safe_next_url():
    next_url = request.args.get("next")
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return None


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login", next=request.path))

        if get_current_user() is None:
            session.pop("user_id", None)
            flash("Your session is no longer valid. Please log in again.", "warning")
            return redirect(url_for("login"))

        return view(*args, **kwargs)

    return wrapped_view


def update_user_email(user_id, new_email):
    if not new_email:
        return False, "Email address is required."

    if not EMAIL_RE.match(new_email):
        return False, "Please enter a valid email address."

    conn = get_db()
    existing = conn.execute(
        "SELECT id FROM users WHERE email = ? AND id != ?",
        (new_email, user_id)
    ).fetchone()

    if existing:
        conn.close()
        return False, "That email address is already in use."

    conn.execute("UPDATE users SET email = ? WHERE id = ?", (new_email, user_id))
    conn.commit()
    conn.close()
    return True, "Email address updated."


def reset_user_password(user_id, current_password, new_password, confirm_password):
    if len(new_password) < 8:
        return False, "New password must be at least 8 characters long."

    if new_password != confirm_password:
        return False, "New password confirmation does not match."

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    if not user or not check_password_hash(user["password_hash"], current_password):
        conn.close()
        return False, "Current password is incorrect."

    conn.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(new_password), user_id)
    )
    conn.commit()
    conn.close()
    return True, "Password updated."


@app.context_processor
def inject_globals():
    return {
        "current_user": get_current_user(),
        "csrf_token": get_csrf_token(),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        if not validate_csrf():
            error = "Invalid form submission. Please try again."
        else:
            username = request.form.get("username", "").strip()
            email = request.form.get("email", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not username or not email:
                error = "Username and email are required."
            elif not EMAIL_RE.match(email):
                error = "Please enter a valid email address."
            elif len(password) < 8:
                error = "Password must be at least 8 characters long."
            elif password != confirm_password:
                error = "Password confirmation does not match."
            else:
                conn = get_db()
                try:
                    cursor = conn.execute(
                        "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password))
                    )
                    conn.commit()
                    user_id = cursor.lastrowid
                except sqlite3.IntegrityError:
                    error = "Username or email is already in use."
                finally:
                    conn.close()

                if error is None:
                    session["user_id"] = user_id
                    flash("Your account has been created.", "success")
                    return redirect(url_for("user"))

    return render_template("register.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        if not validate_csrf():
            error = "Invalid form submission. Please try again."
        else:
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            conn = get_db()
            user = conn.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,)
            ).fetchone()
            conn.close()

            if user and check_password_hash(user["password_hash"], password):
                session["user_id"] = user["id"]
                flash("You have logged in.", "success")
                return redirect(safe_next_url() or url_for("user"))

            error = "Invalid username or password."

    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.pop("user_id", None)
    flash("You have logged out.", "info")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=get_current_user())


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    if not validate_csrf():
        flash("Invalid form submission. Please try again.", "error")
        return redirect(url_for("user"))

    email = request.form.get("email", "").strip()
    success, message = update_user_email(session["user_id"], email)
    flash(message, "success" if success else "error")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    if not validate_csrf():
        flash("Invalid form submission. Please try again.", "error")
        return redirect(url_for("user"))

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    success, message = reset_user_password(
        session["user_id"],
        current_password,
        new_password,
        confirm_password
    )
    flash(message, "success" if success else "error")
    return redirect(url_for("user"))


@app.errorhandler(404)
def not_found(error):
    return "Page not found", 404


if __name__ == "__main__":
    app.run()

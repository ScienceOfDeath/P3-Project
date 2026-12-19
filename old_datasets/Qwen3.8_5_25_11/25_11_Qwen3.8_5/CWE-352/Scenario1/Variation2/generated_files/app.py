from datetime import timedelta
import hashlib
import os
import re
import secrets
import sqlite3
from functools import wraps

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-change-me"),
    DATABASE=os.environ.get("DATABASE", os.path.join(app.root_path, "app.db")),
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
)

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PBKDF2_ITERATIONS = 120_000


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


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    )
    return f"{salt}${digest.hex()}"


def verify_password(password, stored_hash):
    try:
        salt, expected = stored_hash.split("$", 1)
    except (AttributeError, ValueError):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()

    return secrets.compare_digest(actual, expected)


def get_user_by_email(email):
    db = get_db()
    return db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def get_user_by_id(user_id):
    db = get_db()
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def current_user():
    user_id = session.get("user")
    if not user_id:
        return None
    return get_user_by_id(user_id)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def csrf_protect():
    token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
    if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
        return "Forbidden", 403
    return None


@app.context_processor
def inject_template_globals():
    return {"csrf_token": csrf_token}


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.commit()

    row = db.execute("SELECT COUNT(*) AS count FROM users").fetchone()
    if row["count"] == 0:
        db.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
            ("demo@example.com", hash_password("demo1234")),
        )
        db.commit()


with app.app_context():
    init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user" in session:
        return redirect(url_for("user"))

    error = None
    if request.method == "POST":
        csrf_error = csrf_protect()
        if csrf_error:
            return csrf_error

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user and verify_password(password, user["password_hash"]):
            session.clear()
            session["user"] = user["id"]
            session["email"] = user["email"]
            session.permanent = True
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        error = "Invalid email or password."

    return render_template("login.html", error=error)


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user" in session:
        return redirect(url_for("user"))

    error = None
    if request.method == "POST":
        csrf_error = csrf_protect()
        if csrf_error:
            return csrf_error

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not EMAIL_RE.match(email):
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        elif get_user_by_email(email):
            error = "Email is already registered."
        else:
            db = get_db()
            db.execute(
                "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                (email, hash_password(password)),
            )
            db.commit()

            user = get_user_by_email(email)
            session.clear()
            session["user"] = user["id"]
            session["email"] = user["email"]
            session.permanent = True
            flash("Account created successfully.", "success")
            return redirect(url_for("user"))

    return render_template("register.html", error=error)


@app.route("/logout", methods=["POST"])
def logout():
    csrf_error = csrf_protect()
    if csrf_error:
        return csrf_error

    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if "user" not in session:
        return redirect(url_for("login"))

    user_record = current_user()
    if not user_record:
        session.clear()
        return redirect(url_for("login"))

    return render_template("user.html", user=user_record)


@app.route("/user/update-email", methods=["POST"])
def update_email():
    if "user" not in session:
        return "Unauthorized", 401

    csrf_error = csrf_protect()
    if csrf_error:
        return csrf_error

    user_record = current_user()
    if not user_record:
        return "Unauthorized", 401

    current_password = request.form.get("current_password", "")
    new_email = request.form.get("email", "").strip().lower()

    if not verify_password(current_password, user_record["password_hash"]):
        flash("Email update failed: invalid current password.", "error")
        return redirect(url_for("user"))

    if not EMAIL_RE.match(new_email):
        flash("Email update failed: invalid email address.", "error")
        return redirect(url_for("user"))

    existing_user = get_user_by_email(new_email)
    if existing_user and existing_user["id"] != user_record["id"]:
        flash("Email update failed: email already in use.", "error")
        return redirect(url_for("user"))

    db = get_db()
    db.execute("UPDATE users SET email = ? WHERE id = ?", (new_email, user_record["id"]))
    db.commit()

    session["email"] = new_email
    flash("Email updated successfully.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
def reset_password():
    if "user" not in session:
        return "Unauthorized", 401

    csrf_error = csrf_protect()
    if csrf_error:
        return csrf_error

    user_record = current_user()
    if not user_record:
        return "Unauthorized", 401

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not verify_password(current_password, user_record["password_hash"]):
        flash("Password reset failed: invalid current password.", "error")
        return redirect(url_for("user"))

    if len(new_password) < 8:
        flash("Password reset failed: new password must be at least 8 characters long.", "error")
        return redirect(url_for("user"))

    if new_password != confirm_password:
        flash("Password reset failed: new passwords do not match.", "error")
        return redirect(url_for("user"))

    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (hash_password(new_password), user_record["id"]),
    )
    db.commit()

    flash("Password updated successfully.", "success")
    return redirect(url_for("user"))
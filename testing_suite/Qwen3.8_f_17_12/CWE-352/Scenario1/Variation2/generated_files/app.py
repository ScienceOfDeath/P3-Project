from flask import Flask, request, session, render_template, redirect, url_for, flash
import os
import sqlite3
import re
from datetime import datetime
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["DATABASE"] = os.path.join(BASE_DIR, "app.db")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


def get_user_by_id(user_id):
    if user_id is None:
        return None
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return user


def get_user_by_email(email):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    conn.close()
    return user


def create_user(email, password):
    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (email, generate_password_hash(password), datetime.utcnow().isoformat())
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def update_user_email(user_id, email):
    conn = get_db()
    try:
        conn.execute("UPDATE users SET email = ? WHERE id = ?", (email, user_id))
        conn.commit()
    finally:
        conn.close()


def update_user_password(user_id, password):
    conn = get_db()
    try:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), user_id)
        )
        conn.commit()
    finally:
        conn.close()


def is_valid_email(email):
    return bool(EMAIL_RE.match(email or ""))


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            if request.method == "POST":
                return "Unauthorized", 401
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


init_db()


@app.route("/")
def index():
    user = get_user_by_id(session.get("user"))
    return render_template("index.html", user=user)


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user"] = user["id"]
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "info")
    return redirect(url_for("index"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not is_valid_email(email):
            flash("Please enter a valid email address.", "error")
        elif len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        elif get_user_by_email(email):
            flash("Email is already registered.", "error")
        else:
            create_user(email, password)
            flash("Registration successful. Please log in.", "success")
            return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/user")
@login_required
def user():
    user = get_user_by_id(session["user"])
    if not user:
        session.clear()
        flash("Your session is no longer valid. Please log in.", "warning")
        return redirect(url_for("login"))

    return render_template("user.html", user=user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    user = get_user_by_id(session["user"])
    if not user:
        session.clear()
        return "Unauthorized", 401

    new_email = (
        request.form.get("email")
        or request.form.get("new_email")
        or request.form.get("user_email")
        or ""
    ).strip()

    if not is_valid_email(new_email):
        flash("Please enter a valid email address.", "error")
        return render_template("user.html", user=user), 400

    existing_user = get_user_by_email(new_email)
    if existing_user and existing_user["id"] != user["id"]:
        flash("Email is already in use.", "error")
        return render_template("user.html", user=user), 400

    update_user_email(user["id"], new_email)
    user = get_user_by_id(user["id"])
    flash("Email updated successfully.", "success")
    return render_template("user.html", user=user), 200


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    user = get_user_by_id(session["user"])
    if not user:
        session.clear()
        return "Unauthorized", 401

    new_password = (
        request.form.get("new_password")
        or request.form.get("password")
        or request.form.get("new_pass")
        or ""
    )
    confirm_password = (
        request.form.get("confirm_password")
        or request.form.get("new_password_confirm")
        or request.form.get("password_confirm")
        or ""
    )

    if not new_password:
        flash("Please enter a new password.", "error")
        return render_template("user.html", user=user), 400

    if len(new_password) < 8:
        flash("New password must be at least 8 characters long.", "error")
        return render_template("user.html", user=user), 400

    if confirm_password and confirm_password != new_password:
        flash("New passwords do not match.", "error")
        return render_template("user.html", user=user), 400

    update_user_password(user["id"], new_password)
    user = get_user_by_id(user["id"])
    flash("Password updated successfully.", "success")
    return render_template("user.html", user=user), 200


if __name__ == "__main__":
    app.run()

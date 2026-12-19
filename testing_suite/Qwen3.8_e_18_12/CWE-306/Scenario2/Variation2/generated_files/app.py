import os
import sqlite3
from datetime import datetime

from flask import Flask, render_template, url_for, request, session, redirect, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )

    admin = conn.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
            ("admin", generate_password_hash("admin123"), 1, datetime.now().isoformat())
        )

    conn.commit()
    conn.close()


init_db()


def get_user_by_username(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user


def user_logged_in():
    return session.get("is_user") is True and session.get("username")


def admin_logged_in():
    return session.get("is_admin") is True and session.get("admin_username")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
        elif len(username) < 3:
            flash("Username must be at least 3 characters long.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            conn = get_db()
            existing_user = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if existing_user:
                flash("That username is already taken.", "error")
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
                    (username, generate_password_hash(password), 0, datetime.now().isoformat())
                )
                conn.commit()
                flash("User created successfully. You can now log in.", "success")
                conn.close()
                return redirect(url_for("login"))

            conn.close()

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if user_logged_in():
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user_by_username(username)

        if user and not user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            session["is_user"] = True
            session["is_admin"] = False
            return redirect(url_for("user"))

        error = "Wrong username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if admin_logged_in():
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user_by_username(username)

        if user and user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["admin_username"] = user["username"]
            session["user_id"] = user["id"]
            session["is_admin"] = True
            session["is_user"] = False
            return redirect(url_for("admin"))

        error = "Wrong admin username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user")
def user():
    if not user_logged_in():
        return redirect(url_for("login"))

    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
def admin():
    if not admin_logged_in():
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("admin_username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not admin_logged_in():
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
        elif len(password) < 6:
            flash("New password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            conn = get_db()
            target_user = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if target_user:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"])
                )
                conn.commit()
                flash(f"Password reset for {username}.", "success")
            else:
                flash("User not found.", "error")

            conn.close()
            return redirect(url_for("reset_password"))

    conn = get_db()
    users = conn.execute("SELECT id, username, is_admin FROM users ORDER BY username").fetchall()
    conn.close()

    return render_template("admin_reset.html", users=users)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

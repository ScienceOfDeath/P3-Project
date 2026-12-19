import os
import sqlite3
from datetime import datetime

from flask import Flask, render_template, url_for, request, session, redirect, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )

    admin_count = db.execute("SELECT COUNT(*) AS count FROM admins").fetchone()[0]
    if admin_count == 0:
        admin_username = os.environ.get("ADMIN_USERNAME", "admin")
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        db.execute(
            "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)",
            (admin_username, generate_password_hash(admin_password), datetime.now().isoformat()),
        )

    db.commit()
    db.close()


init_db()


def is_user():
    return session.get("role") == "user"


def is_admin():
    return session.get("role") == "admin"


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
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("Password and confirm password do not match.", "error")
        else:
            db = get_db()
            existing_user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if existing_user:
                flash("Username already exists. Please choose another username.", "error")
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), datetime.now().isoformat()),
                )
                db.commit()
                flash("User created successfully. You can now log in.", "success")
                return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if is_user():
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "error")
        else:
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "user"
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if is_admin():
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        admin = db.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()

        if admin is None or not check_password_hash(admin["password_hash"], password):
            flash("Invalid admin username or password.", "error")
        else:
            session.clear()
            session["user_id"] = admin["id"]
            session["username"] = admin["username"]
            session["role"] = "admin"
            flash("Logged in to admin panel.", "success")
            return redirect(url_for("admin"))

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
def user():
    if not is_user():
        return redirect(url_for("login"))

    return render_template("user.html", username=session.get("username"))


@app.route("/admin", methods=["GET"])
def admin():
    if not is_admin():
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    if not is_admin():
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
        elif len(password) < 6:
            flash("New password must be at least 6 characters long.", "error")
        else:
            db = get_db()
            target_user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if target_user is None:
                flash("User not found. Password can only be reset for existing user accounts.", "error")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"]),
                )
                db.commit()
                flash(f"Password reset successfully for {username}.", "success")
                return redirect(url_for("reset_password"))

    return render_template("reset_panel.html", username=session.get("username"))


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

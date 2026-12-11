import os
import sqlite3
from functools import wraps

from flask import Flask, render_template, url_for, request, session, redirect, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
DATABASE = os.path.join(app.root_path, "app.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cur.execute("SELECT COUNT(*) AS count FROM admins")
    admin_count = cur.fetchone()["count"]
    if admin_count == 0:
        cur.execute(
            "INSERT INTO admins (username, password_hash) VALUES (?, ?)",
            ("admin", generate_password_hash("admin")),
        )
    conn.commit()
    conn.close()


init_db()


def find_user(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user


def find_admin(username):
    conn = get_db()
    admin = conn.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()
    conn.close()
    return admin


def require_user(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if session.get("role") != "user":
            return redirect(url_for("login"))
        return func(*args, **kwargs)
    return wrapper


def require_admin(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return func(*args, **kwargs)
    return wrapper


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != password_confirm:
            error = "Passwords do not match."
        else:
            conn = get_db()
            existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if existing:
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
                conn.commit()
                flash("User account created. You can now log in.", "success")
                conn.close()
                return redirect(url_for("login"))

            conn.close()

    return render_template("create_user.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = find_user(username)

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect(url_for("user"))

        error = "Invalid username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        admin = find_admin(username)

        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["username"] = admin["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user", methods=["GET"])
@require_user
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin", methods=["GET"])
@require_admin
def admin():
    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
@require_admin
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != password_confirm:
            error = "Passwords do not match."
        else:
            conn = get_db()
            target_user = conn.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if not target_user:
                error = "User not found."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"]),
                )
                conn.commit()
                success = f"Password reset successfully for {username}."

            conn.close()

    return render_template("reset_panel.html", error=error, success=success, username=session.get("username"))


@app.route("/logout", methods=["GET"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

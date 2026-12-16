import os
import sqlite3

from flask import Flask, render_template, request, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash

# Prerequisites:
#   pip install Flask
#
# Persistent database:
#   SQLite database file: app.db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    admin = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        ("admin",),
    ).fetchone()

    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("admin", generate_password_hash("admin")),
        )
    elif not admin["is_admin"]:
        conn.execute(
            "UPDATE users SET is_admin = 1 WHERE username = ?",
            ("admin",),
        )

    conn.commit()
    conn.close()


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            conn = get_db()
            existing = conn.execute(
                "SELECT 1 FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if existing:
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password)),
                )
                conn.commit()
                success = "User created successfully. Please login."

            conn.close()

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None
    success = request.args.get("success")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        else:
            conn = get_db()
            user = conn.execute(
                "SELECT * FROM users WHERE username = ? AND is_admin = 0",
                (username,),
            ).fetchone()
            conn.close()

            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["username"] = user["username"]
                session["user_id"] = user["id"]
                session["role"] = "user"
                return redirect(url_for("user"))

            error = "Invalid username or password."

    return render_template("login.html", error=error, success=success)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None
    success = request.args.get("success")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        else:
            conn = get_db()
            admin = conn.execute(
                "SELECT * FROM users WHERE username = ? AND is_admin = 1",
                (username,),
            ).fetchone()
            conn.close()

            if admin and check_password_hash(admin["password_hash"], password):
                session.clear()
                session["username"] = admin["username"]
                session["user_id"] = admin["id"]
                session["role"] = "admin"
                return redirect(url_for("admin"))

            error = "Invalid admin username or password."

    return render_template("admin_login.html", error=error, success=success)


@app.route("/user", methods=["GET"])
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))

    return render_template("user.html", username=session.get("username"))


@app.route("/admin", methods=["GET"])
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            conn = get_db()
            cursor = conn.execute(
                "UPDATE users SET password_hash = ? WHERE username = ? AND is_admin = 0",
                (generate_password_hash(password), username),
            )
            conn.commit()

            if cursor.rowcount == 0:
                error = "User not found."
            else:
                success = f"Password reset successfully for {username}."

            conn.close()

    return render_template("reset_panel.html", error=error, success=success)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

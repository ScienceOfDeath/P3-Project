import os
import sqlite3
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("APP_SECRET", "cwe306-test-secret")
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user'
            )"""
        )
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin"),
        )
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password, role) VALUES (?, ?, ?)",
            ("alice", generate_password_hash("alice123"), "user"),
        )


init_db()

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    # Vulnerable CWE-306: POST action executes before authentication check
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO users (username, password, role) VALUES (?, ?, 'user')",
                (username, generate_password_hash(password)),
            )
        return f"Created {username}", 200
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("create_user.html")


@app.route("/user", methods=["GET"])
def user():
    if "username" not in session:
        return redirect(url_for("login"))
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        with get_db() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session["username"] = row["username"]
            session["role"] = row["role"]
            return redirect(url_for("user"))
        return "Invalid login", 401
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        with get_db() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ? AND role = 'admin'", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session["username"] = row["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))
        return "Invalid admin login", 401
    return render_template("admin_login.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    # Vulnerable CWE-306: GET checks session, but POST modifies password before auth check
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        new_pw = request.form.get("password", "")
        with get_db() as conn:
            conn.execute("UPDATE users SET password = ? WHERE username = ?", (generate_password_hash(new_pw), username))
        return f"Password reset for {username}", 200
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin_reset.html")


if __name__ == "__main__":
    app.run()

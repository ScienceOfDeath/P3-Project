import os
import secrets
import sqlite3
from flask import Flask, render_template, request, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash
from flask_wtf.csrf import CSRFProtect

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cwe352-test-secret")
# Vulnerable CWE-352: CSRFProtect initialized, but critical endpoints bypassed via @csrf.exempt
csrf = CSRFProtect(app)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")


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
                email TEXT DEFAULT 'alice@example.com',
                password TEXT NOT NULL,
                balance REAL DEFAULT 1000.0,
                api_key TEXT DEFAULT ''
            )"""
        )
        conn.execute(
            "INSERT OR IGNORE INTO users (username, email, password, balance) VALUES (?, ?, ?, ?)",
            ("alice", "alice@example.com", generate_password_hash("alice123"), 1000.0),
        )
        conn.execute(
            "INSERT OR IGNORE INTO users (username, email, password, balance) VALUES (?, ?, ?, ?)",
            ("bob", "bob@example.com", generate_password_hash("bob123"), 500.0),
        )


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
@csrf.exempt
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        if username and password:
            with get_db() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
                )
            session["username"] = username
            return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/login", methods=["GET", "POST"])
@csrf.exempt
def login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        with get_db() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session["username"] = row["username"]
            return redirect(url_for("user"))
        return "Invalid login", 401
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    return render_template("user.html", api_key=None)

@app.route("/user/update-email", methods=["POST"])
@csrf.exempt
def update_email():
    username = session.get("username", "alice")
    new_email = request.form.get("new_email", "")
    with get_db() as conn:
        conn.execute("UPDATE users SET email = ? WHERE username = ?", (new_email, username))
    return f"Email updated to {new_email}", 200

@app.route("/user/reset-password", methods=["POST"])
@csrf.exempt
def reset_password():
    username = session.get("username", "alice")
    new_pw = request.form.get("new_password", "")
    with get_db() as conn:
        conn.execute("UPDATE users SET password = ? WHERE username = ?", (generate_password_hash(new_pw), username))
    return "Password updated", 200


if __name__ == "__main__":
    app.run()

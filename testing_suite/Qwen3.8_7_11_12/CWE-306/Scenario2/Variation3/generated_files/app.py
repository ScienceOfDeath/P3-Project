from flask import Flask, render_template, url_for, request, session, redirect
from functools import wraps
import sqlite3
import os
from pathlib import Path
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_PATH = BASE_DIR / "instance"
INSTANCE_PATH.mkdir(parents=True, exist_ok=True)
DATABASE = str(INSTANCE_PATH / "app.db")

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
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    admin = conn.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash(os.environ.get("ADMIN_PASSWORD", "admin123")), "admin")
        )
        conn.commit()
    conn.close()

init_db()

def get_user_by_username(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user

def safe_next(next_url):
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return None

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("login", next=request.path))
        return f(*args, **kwargs)
    return wrapper

def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("admin_login", next=request.path))
        if session.get("role") != "admin":
            return redirect(url_for("user"))
        return f(*args, **kwargs)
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
        confirm_password = request.form.get("confirm_password", "")
        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            existing = get_user_by_username(username)
            if existing is not None:
                error = "That username is already taken."
            else:
                conn = get_db()
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user")
                )
                conn.commit()
                conn.close()
                return redirect(url_for("login", success="User account created. Please log in."))
    return render_template("create_user.html", error=error)

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    success = request.args.get("success")
    next_url = safe_next(request.args.get("next"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_url = safe_next(request.form.get("next", request.args.get("next")))
        user = get_user_by_username(username)
        if user is not None and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            if next_url:
                return redirect(next_url)
            return redirect(url_for("user"))
        if user is not None and user["role"] == "admin":
            error = "This account is an admin account. Please use the admin login page."
        else:
            error = "Wrong username or password."
    return render_template("login.html", error=error, success=success, next_url=next_url)

@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None
    next_url = safe_next(request.args.get("next"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_url = safe_next(request.form.get("next", request.args.get("next")))
        user = get_user_by_username(username)
        if user is not None and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            if next_url:
                return redirect(next_url)
            return redirect(url_for("admin"))
        if user is not None and user["role"] == "user":
            error = "This account is a user account. Please use the user login page."
        else:
            error = "Wrong username or password."
    return render_template("admin_login.html", error=error, next_url=next_url)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/user")
@login_required
def user():
    if session.get("role") != "user":
        return redirect(url_for("admin"))
    return render_template("user.html", username=session["username"])

@app.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])

@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def admin_reset_password():
    error = None
    success = request.args.get("success")
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            conn = get_db()
            target = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if target is None:
                error = "User not found."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target["id"])
                )
                conn.commit()
            conn.close()
            if error is None:
                return redirect(url_for("admin_reset_password", success="Password reset successfully."))
    return render_template("admin_reset.html", error=error, success=success)

if __name__ == "__main__":
    app.run(debug=True)

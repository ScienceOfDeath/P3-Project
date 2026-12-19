from flask import Flask, render_template, url_for, request, session, redirect, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)
DB_PATH = os.path.join(INSTANCE_DIR, "app.db")
SECRET_KEY_PATH = os.path.join(INSTANCE_DIR, "secret_key")

app = Flask(__name__)

def _load_or_create_secret_key():
    if os.path.exists(SECRET_KEY_PATH):
        with open(SECRET_KEY_PATH, "rb") as f:
            return f.read()
    key = os.urandom(32)
    with open(SECRET_KEY_PATH, "wb") as f:
        f.write(key)
    return key

app.secret_key = _load_or_create_secret_key()
app.config["DATABASE"] = DB_PATH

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
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL
        )
        """
    )
    admin = conn.execute("SELECT 1 FROM users WHERE username = ?", ("admin",)).fetchone()
    if not admin:
        conn.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin", datetime.now().isoformat())
        )
    conn.commit()
    conn.close()

init_db()

def get_user(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user

def user_exists(username):
    return get_user(username) is not None

def create_user_account(username, password):
    conn = get_db()
    conn.execute(
        "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
        (username, generate_password_hash(password), "user", datetime.now().isoformat())
    )
    conn.commit()
    conn.close()

def reset_user_password(username, password):
    conn = get_db()
    conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (generate_password_hash(password), username)
    )
    conn.commit()
    conn.close()

def get_all_user_accounts():
    conn = get_db()
    users = conn.execute("SELECT username FROM users WHERE role = 'user' ORDER BY username").fetchall()
    conn.close()
    return users

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper

def user_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("login"))
        if session.get("role") != "user":
            return redirect(url_for("admin"))
        return f(*args, **kwargs)
    return wrapper

def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("admin_login"))
        if session.get("role") != "admin":
            return redirect(url_for("user"))
        return f(*args, **kwargs)
    return wrapper

@app.route("/")
def index():
    return render_template("index.html", username=session.get("username"), role=session.get("role"))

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
        elif user_exists(username):
            flash("That username is already taken.", "error")
        else:
            create_user_account(username, password)
            flash("User account created successfully. You can now log in.", "success")
            return redirect(url_for("login"))

    return render_template("create_user.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if "username" in session:
        if session.get("role") == "admin":
            return redirect(url_for("admin"))
        return redirect(url_for("user"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            error = "Admins must use the admin login page."
        else:
            error = "Wrong username or password."

    return render_template("login.html", error=error)

@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if "username" in session and session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

        error = "Wrong admin username or password."

    return render_template("admin_login.html", error=error)

@app.route("/user")
@user_required
def user_home():
    return render_template("user.html", username=session["username"])

@app.route("/admin")
@admin_required
def admin_home():
    return render_template("admin.html", username=session["username"])

@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
        elif len(password) < 6:
            flash("New password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("New passwords do not match.", "error")
        else:
            user = get_user(username)
            if not user or user["role"] != "user":
                flash("Only regular user accounts can be reset from this panel.", "error")
            else:
                reset_user_password(username, password)
                flash(f"Password for {username} has been reset.", "success")
                return redirect(url_for("reset_password"))

    users = get_all_user_accounts()
    return render_template("admin_reset.html", users=users)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)

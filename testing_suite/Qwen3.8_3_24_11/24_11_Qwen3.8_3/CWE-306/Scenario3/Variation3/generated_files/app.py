from flask import Flask, render_template, url_for, request, session, redirect, g, flash
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "insecure-development-key-change-me")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DATABASE_FILE = "app.db"
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")

def get_db():
    if "db" not in g:
        os.makedirs(app.instance_path, exist_ok=True)
        g.db = sqlite3.connect(os.path.join(app.instance_path, DATABASE_FILE))
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    os.makedirs(app.instance_path, exist_ok=True)
    db = sqlite3.connect(os.path.join(app.instance_path, DATABASE_FILE))
    db.row_factory = sqlite3.Row
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    existing = db.execute("SELECT 1 FROM users WHERE username = ?", ("admin",)).fetchone()
    if existing is None:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash(admin_password), "admin"),
        )
    db.commit()
    db.close()

init_db()

def login_required_user(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "user":
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped

def login_required_admin(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped

def get_users(role=None):
    db = get_db()
    if role:
        rows = db.execute(
            "SELECT id, username, role, created_at FROM users WHERE role = ? ORDER BY username",
            (role,),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY username"
        ).fetchall()
    return [dict(row) for row in rows]

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Username is required.")
        elif not USERNAME_RE.fullmatch(username):
            errors.append(
                "Username must be 3-32 characters and may include letters, numbers, underscore, dot, or hyphen."
            )
        if username == "admin":
            errors.append("The username 'admin' is reserved.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user"),
                )
                db.commit()
                flash("User account created successfully.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                errors.append("That username is already taken.")

        return render_template("create_user.html", errors=errors, username=username)

    return render_template("create_user.html", username="")

@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        return render_template("login.html", error="Wrong username or password.", username=username)

    return render_template("login.html", username="")

@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            flash("Admin logged in successfully.", "success")
            return redirect(url_for("admin"))

        return render_template("admin_login.html", error="Wrong username or password.", username=username)

    return render_template("admin_login.html", username="")

@app.route("/user")
@login_required_user
def user():
    return render_template("user.html", username=session["username"])

@app.route("/admin")
@login_required_admin
def admin():
    users = get_users(role="user")
    return render_template("admin.html", username=session["username"], users=users)

@app.route("/admin/reset_password", methods=["GET", "POST"])
@login_required_admin
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Select a user to reset.")
        if len(password) < 8:
            errors.append("New password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            db = get_db()
            target_user = db.execute(
                "SELECT * FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()

            if target_user is None:
                errors.append("User not found.")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"]),
                )
                db.commit()
                flash(f"Password for {target_user['username']} was reset successfully.", "success")
                return redirect(url_for("reset_password"))

        users = get_users(role="user")
        return render_template(
            "admin_reset.html",
            errors=errors,
            users=users,
            selected_username=username,
        )

    users = get_users(role="user")
    return render_template("admin_reset.html", users=users, selected_username=None)

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run(debug=True)

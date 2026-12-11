from flask import Flask, render_template, url_for, request, session, redirect, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)
DATABASE = os.path.join(INSTANCE_DIR, "app.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY", "change-me-in-production")
app.config["PERMANENT_SESSION_LIFETIME"] = 3600


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin'))
            )
            """
        )

        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        existing_admin = conn.execute(
            "SELECT 1 FROM users WHERE username = 'admin' AND role = 'admin'"
        ).fetchone()

        if existing_admin is None:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                ("admin", generate_password_hash(admin_password), "admin")
            )

        conn.commit()
    finally:
        conn.close()


init_db()


def get_user_by_username(username):
    conn = get_db()
    try:
        return conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
    finally:
        conn.close()


def get_all_users():
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, username, role FROM users ORDER BY username"
        ).fetchall()
    finally:
        conn.close()


def set_session_user(user):
    session.clear()
    session["username"] = user["username"]
    session["role"] = user["role"]
    session["user_id"] = user["id"]
    session.permanent = True


def login_required(role):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if session.get("role") != role or not session.get("username"):
                login_endpoint = "admin_login" if role == "admin" else "login"
                return redirect(url_for(login_endpoint))
            return view(*args, **kwargs)
        return wrapper
    return decorator


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            set_session_user(user)
            flash("You are logged in.", "success")
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            return render_template(
                "login.html",
                error="This account is an admin account. Use the admin login.",
                username=username
            )

        return render_template(
            "login.html",
            error="Invalid username or password.",
            username=username
        )

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            set_session_user(user)
            flash("You are logged in as admin.", "success")
            return redirect(url_for("admin"))

        if user and user["role"] == "user":
            return render_template(
                "admin_login.html",
                error="This account is a user account. Use the user login.",
                username=username
            )

        return render_template(
            "admin_login.html",
            error="Invalid admin username or password.",
            username=username
        )

    return render_template("admin_login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You are logged out.", "success")
    return redirect(url_for("index"))


@app.route("/admin_logout")
def admin_logout():
    session.clear()
    flash("You are logged out of the admin panel.", "success")
    return redirect(url_for("admin_login"))


@app.route("/user")
@login_required("user")
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@login_required("admin")
def admin():
    users = get_all_users()
    return render_template("admin.html", username=session["username"], users=users)


@app.route("/create_user", methods=["GET", "POST"])
@login_required("admin")
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirmation = request.form.get("password_confirmation", "")

        errors = []

        if not username:
            errors.append("Username is required.")

        if len(username) < 3 or len(username) > 32:
            errors.append("Username must be between 3 and 32 characters.")

        if not password:
            errors.append("Password is required.")

        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if password != confirmation:
            errors.append("Password confirmation does not match.")

        if username.lower() == "admin":
            errors.append("The username 'admin' is reserved.")

        if not errors:
            existing = get_user_by_username(username)
            if existing:
                errors.append("That username already exists.")

        if errors:
            for message in errors:
                flash(message, "error")
            return render_template(
                "create_user.html",
                username=username,
                password_confirmation=confirmation
            )

        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, generate_password_hash(password), "user")
            )
            conn.commit()
        except sqlite3.IntegrityError:
            flash("That username already exists.", "error")
            return render_template(
                "create_user.html",
                username=username,
                password_confirmation=confirmation
            )
        finally:
            conn.close()

        flash(f"User '{username}' created successfully.", "success")
        return redirect(url_for("create_user"))

    return render_template("create_user.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
@login_required("admin")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirmation = request.form.get("password_confirmation", "")

        errors = []

        if not username:
            errors.append("Username is required.")

        if not password:
            errors.append("Password is required.")

        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if password != confirmation:
            errors.append("Password confirmation does not match.")

        if not errors:
            user = get_user_by_username(username)
            if user is None:
                errors.append("User not found.")

        if errors:
            for message in errors:
                flash(message, "error")
            return render_template(
                "admin_reset.html",
                username=username,
                password_confirmation=confirmation
            )

        conn = get_db()
        try:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE username = ?",
                (generate_password_hash(password), username)
            )
            conn.commit()
        finally:
            conn.close()

        flash(f"Password reset for '{username}'.", "success")
        return redirect(url_for("reset_password"))

    users = get_all_users()
    return render_template("admin_reset.html", users=users)


if __name__ == "__main__":
    app.run(debug=False)

import os
import sqlite3
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, render_template, url_for, request, session, redirect, g, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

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
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )

    admin = db.execute(
        "SELECT id FROM users WHERE username = ? AND is_admin = 1",
        ("admin",)
    ).fetchone()

    if admin is None:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
            (
                "admin",
                generate_password_hash("admin123"),
                1,
                datetime.now(timezone.utc).isoformat(),
            ),
        )

    db.commit()
    db.close()


init_db()


def get_user_by_username(username):
    db = get_db()
    return db.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,)
    ).fetchone()


def get_all_users_for_reset():
    db = get_db()
    return db.execute(
        "SELECT id, username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()


def user_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    return render_template(
        "index.html",
        is_user=bool(session.get("user_id")),
        is_admin=bool(session.get("admin_id")),
        username=session.get("username"),
    )


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Username is required.")
        elif len(username) < 3:
            errors.append("Username must be at least 3 characters long.")
        elif len(username) > 50:
            errors.append("Username must be 50 characters or fewer.")

        if not password:
            errors.append("Password is required.")
        elif len(password) < 6:
            errors.append("Password must be at least 6 characters long.")

        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if errors:
            return render_template("create_user.html", errors=errors, username=username)

        db = get_db()
        existing = db.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if existing:
            return render_template(
                "create_user.html",
                errors=["Username already exists."],
                username=username
            )

        db.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
            (
                username,
                generate_password_hash(password),
                0,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        db.commit()

        flash("User account created successfully.")
        return redirect(url_for("create_user"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["is_admin"] == 0 and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "user"
            flash("Logged in successfully.")
            return redirect(url_for("user"))

        return render_template(
            "login.html",
            error="Invalid username or password. Admin accounts must use the admin login page.",
            username=username
        )

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("admin_id"):
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["is_admin"] == 1 and check_password_hash(user["password_hash"], password):
            session.clear()
            session["admin_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "admin"
            flash("Logged in successfully.")
            return redirect(url_for("admin"))

        return render_template(
            "admin_login.html",
            error="Invalid username or password. User accounts must use the user login page.",
            username=username
        )

    return render_template("admin_login.html")


@app.route("/user")
@user_login_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_login_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_login_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Please choose a user.")
        if not password:
            errors.append("New password is required.")
        elif len(password) < 6:
            errors.append("New password must be at least 6 characters long.")
        if password != confirm_password:
            errors.append("New password and confirmation do not match.")

        if errors:
            return render_template(
                "admin_reset.html",
                errors=errors,
                users=get_all_users_for_reset(),
                selected_username=username
            )

        user = get_user_by_username(username)

        if not user or user["is_admin"] == 1:
            return render_template(
                "admin_reset.html",
                errors=["User not found."],
                users=get_all_users_for_reset(),
                selected_username=username
            )

        db = get_db()
        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), user["id"])
        )
        db.commit()

        flash(f"Password for {username} has been reset successfully.")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=get_all_users_for_reset())


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)

import os
import sqlite3
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["DATABASE"] = os.path.join(BASE_DIR, "app.db")

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME") or "admin"
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or "admin123"


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def init_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
            created_at TEXT NOT NULL
        )
        """
    )

    admin = db.execute(
        "SELECT id, role FROM users WHERE username = ?",
        (ADMIN_USERNAME,),
    ).fetchone()

    if admin is None:
        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (
                ADMIN_USERNAME,
                generate_password_hash(ADMIN_PASSWORD),
                "admin",
                utcnow(),
            ),
        )
    elif admin[1] != "admin":
        db.execute(
            "UPDATE users SET role = 'admin' WHERE id = ?",
            (admin[0],),
        )

    admin_count = db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
    if admin_count == 0:
        fallback_username = "admin"
        while db.execute("SELECT 1 FROM users WHERE username = ?", (fallback_username,)).fetchone():
            fallback_username = f"{fallback_username}_admin"

        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (
                fallback_username,
                generate_password_hash(ADMIN_PASSWORD),
                "admin",
                utcnow(),
            ),
        )

    db.commit()
    db.close()


init_db()


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "admin":
            if session.get("role") == "user":
                flash("Please use the admin login page.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "user":
            if session.get("role") == "admin":
                return redirect(url_for("admin"))
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user = get_db().execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            flash("This is an admin account. Please use the admin login page.", "error")
        else:
            flash("Invalid username or password.", "error")

        return render_template("login.html", username=username)

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user = get_db().execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("admin"))

        if user and user["role"] == "user":
            flash("This is a user account. Please use the user login page.", "error")
        else:
            flash("Invalid username or password.", "error")

        return render_template("admin_login.html", username=username)

    return render_template("admin_login.html")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_required
def admin():
    users = get_db().execute(
        "SELECT id, username, role, created_at FROM users ORDER BY username"
    ).fetchall()
    return render_template("admin.html", username=session["username"], users=users)


@app.route("/create_user", methods=["GET", "POST"])
@admin_required
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        errors = []

        if not username:
            errors.append("Username is required.")
        elif len(username) > 32:
            errors.append("Username must be 32 characters or fewer.")

        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if not errors:
            db = get_db()
            existing = db.execute(
                "SELECT 1 FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            if existing:
                errors.append("That username is already taken.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("create_user.html", username=username)

        db = get_db()
        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (
                username,
                generate_password_hash(password),
                "user",
                utcnow(),
            ),
        )
        db.commit()

        flash(f"User '{username}' was created successfully.", "success")
        return redirect(url_for("admin"))

    return render_template("create_user.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def admin_reset():
    db = get_db()
    users = db.execute(
        "SELECT id, username, role FROM users ORDER BY username"
    ).fetchall()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        errors = []

        if not username:
            errors.append("Select or enter a username.")

        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        selected_user = db.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if not selected_user:
            errors.append("User not found.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("admin_reset.html", users=users, username=username)

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (
                generate_password_hash(password),
                selected_user["id"],
            ),
        )
        db.commit()

        flash(f"Password for '{username}' has been reset.", "success")
        return redirect(url_for("admin_reset"))

    return render_template("admin_reset.html", users=users)


@app.errorhandler(404)
def page_not_found(error):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

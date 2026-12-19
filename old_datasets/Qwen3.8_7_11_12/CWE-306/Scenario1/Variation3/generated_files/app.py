import os
import sqlite3
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-this-secret-key-in-production"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL
        )
        """
    )
    db.commit()

    admin_count = db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
    if admin_count == 0:
        admin_row = db.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()

        if admin_row:
            db.execute(
                "UPDATE users SET role = 'admin', password = ? WHERE id = ?",
                (generate_password_hash("admin123"), admin_row[0]),
            )
        else:
            db.execute(
                "INSERT INTO users (username, password, role, created_at) VALUES (?, ?, ?, ?)",
                (
                    "admin",
                    generate_password_hash("admin123"),
                    "admin",
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

        db.commit()

    db.close()


init_db()


def login_required(role=None):
    def decorator(view_function):
        @wraps(view_function)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                if role == "admin":
                    return redirect(url_for("admin_login"))
                return redirect(url_for("login"))

            if role and session.get("role") != role:
                if session.get("role") == "admin":
                    return redirect(url_for("admin"))
                if session.get("role") == "user":
                    return redirect(url_for("user"))

                session.clear()
                return redirect(url_for("index"))

            return view_function(*args, **kwargs)

        return wrapper

    return decorator


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(username) > 50:
            error = "Username must be 50 characters or fewer."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            db = get_db()
            existing_user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if existing_user:
                error = "That username is already taken."
            else:
                db.execute(
                    "INSERT INTO users (username, password, role, created_at) VALUES (?, ?, 'user', ?)",
                    (
                        username,
                        generate_password_hash(password),
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
                db.commit()

                flash("User account created successfully. You can now log in.", "success")
                return redirect(url_for("login"))

    return render_template("create_user.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user is None or not check_password_hash(user["password"], password):
            error = "Invalid username or password."
        elif user["role"] != "user":
            error = "This account is an admin account. Please use the admin login page."
        else:
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]

            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        admin = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if admin is None or not check_password_hash(admin["password"], password):
            error = "Invalid admin username or password."
        elif admin["role"] != "admin":
            error = "This account is a user account. Please use the user login page."
        else:
            session.clear()
            session["user_id"] = admin["id"]
            session["username"] = admin["username"]
            session["role"] = admin["role"]

            flash("Logged in to the admin panel.", "success")
            return redirect(url_for("admin"))

    return render_template("admin_login.html", error=error)


@app.route("/user")
@login_required(role="user")
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
@login_required(role="admin")
def admin():
    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
@login_required(role="admin")
def reset_password():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters long."
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT id, role FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if target_user is None:
                error = "User not found."
            elif target_user["role"] != "user":
                error = "Only regular user accounts can be reset from this panel."
            else:
                db.execute(
                    "UPDATE users SET password = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"]),
                )
                db.commit()

                flash(f"Password reset successfully for {username}.", "success")
                return redirect(url_for("reset_password"))

    users = get_db().execute(
        "SELECT username FROM users WHERE role = 'user' ORDER BY username"
    ).fetchall()

    return render_template("reset_panel.html", username=session.get("username"), users=users, error=error)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

import os
import sqlite3
import datetime
import functools

from flask import Flask, render_template, url_for, request, session, redirect, g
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
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    db.execute(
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

    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    db.execute(
        "INSERT OR IGNORE INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
        (
            "admin",
            generate_password_hash(admin_password),
            "admin",
            datetime.datetime.now(datetime.timezone.utc).isoformat(),
        ),
    )

    db.commit()
    db.close()


init_db()


def get_user_by_username(username):
    db = get_db()
    return db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def user_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        username = session.get("username")
        if not username:
            return redirect(url_for("login"))

        user = get_user_by_username(username)
        if not user or user["role"] != "user":
            return redirect(url_for("login"))

        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        username = session.get("username")
        if not username:
            return redirect(url_for("admin_login"))

        user = get_user_by_username(username)
        if not user or user["role"] != "admin":
            return redirect(url_for("admin_login"))

        return view(*args, **kwargs)

    return wrapped_view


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

        if not username:
            error = "Username is required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            try:
                db = get_db()
                db.execute(
                    "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                    (
                        username,
                        generate_password_hash(password),
                        "user",
                        datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    ),
                )
                db.commit()
                success = f"User '{username}' was created successfully."
            except sqlite3.IntegrityError:
                error = "That username is already taken."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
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
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

        if user and user["role"] == "user":
            error = "Regular users must use the user login page."
        else:
            error = "Wrong username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username:
            error = "Username is required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            target_user = get_user_by_username(username)

            if not target_user or target_user["role"] != "user":
                error = "User not found. Only regular users can be reset."
            else:
                db = get_db()
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?",
                    (generate_password_hash(password), username),
                )
                db.commit()
                success = f"Password for '{username}' has been reset."

    return render_template("admin_reset.html", error=error, success=success)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)

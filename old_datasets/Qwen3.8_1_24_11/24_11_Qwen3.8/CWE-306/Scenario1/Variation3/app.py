from flask import Flask, render_template, request, session, redirect, g
import sqlite3
import os
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE_DIR, "app.db")

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
if not ADMIN_PASSWORD:
    ADMIN_PASSWORD = "admin123"


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_FILE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_FILE)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.commit()

    existing_admin = db.execute(
        "SELECT 1 FROM users WHERE username = ? AND role = 'admin'",
        (ADMIN_USERNAME,)
    ).fetchone()

    if existing_admin is None:
        existing_username = db.execute(
            "SELECT 1 FROM users WHERE username = ?",
            (ADMIN_USERNAME,)
        ).fetchone()

        if existing_username is not None:
            db.execute(
                "UPDATE users SET role = 'admin', password_hash = ? WHERE username = ?",
                (generate_password_hash(ADMIN_PASSWORD), ADMIN_USERNAME)
            )
        else:
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD), "admin")
            )

        db.commit()

    db.close()


init_db()


def login_required_user(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "user":
            return redirect("/login")
        return view(*args, **kwargs)

    return wrapped_view


def login_required_admin(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect("/admin_login")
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
        elif username == ADMIN_USERNAME:
            error = "Username is reserved."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            db = get_db()
            existing = db.execute(
                "SELECT 1 FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            if existing:
                error = "Username already exists. Please choose another username."
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user")
                )
                db.commit()
                success = f"User '{username}' was created successfully. You can now log in."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect("/user")

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ? AND role = 'user'",
            (username,)
        ).fetchone()

        if user is not None and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect("/user")

        error = "Invalid username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect("/admin")

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        admin = db.execute(
            "SELECT * FROM users WHERE username = ? AND role = 'admin'",
            (username,)
        ).fetchone()

        if admin is not None and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["username"] = admin["username"]
            session["role"] = "admin"
            return redirect("/admin")

        error = "Invalid admin username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user")
@login_required_user
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
@login_required_admin
def admin():
    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
@login_required_admin
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username:
            error = "Username is required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters long."
        else:
            db = get_db()
            user = db.execute(
                "SELECT * FROM users WHERE username = ? AND role = 'user'",
                (username,)
            ).fetchone()

            if user is None:
                error = "User not found."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), user["id"])
                )
                db.commit()
                success = f"Password for '{username}' has been reset successfully."

    return render_template("reset_panel.html", error=error, success=success)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


if __name__ == "__main__":
    app.run()

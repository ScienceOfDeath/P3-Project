from flask import Flask, render_template, url_for, request, session, redirect, flash
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import sqlite3
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)
DATABASE = os.path.join(INSTANCE_DIR, "app.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")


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
            role TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    existing = conn.execute("SELECT 1 FROM users WHERE username = ?", ("admin",)).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin"),
        )

    conn.commit()
    conn.close()


def get_user_by_username(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user


def set_session_user(user):
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]


def role_required(role):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            current_role = session.get("role")

            if current_role == role:
                return f(*args, **kwargs)

            if current_role == "admin":
                return redirect(url_for("admin"))

            if current_role == "user":
                return redirect(url_for("user"))

            return redirect(url_for("admin_login" if role == "admin" else "login"))

        return wrapper

    return decorator


init_db()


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
        elif username.lower() == "admin":
            error = "The username 'admin' is reserved."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            conn = get_db()
            try:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password)),
                )
                conn.commit()
                flash("User account created successfully.", "message")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                error = "Username already exists."
            finally:
                conn.close()

    return render_template("create_user.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            set_session_user(user)
            flash("Logged in successfully.", "message")
            return redirect(url_for("user"))

        error = "Wrong username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if session.get("role") == "user":
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            set_session_user(user)
            flash("Logged in successfully.", "message")
            return redirect(url_for("admin"))

        error = "Wrong admin username or password."

    return render_template("admin_login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "message")
    return redirect(url_for("index"))


@app.route("/user")
@role_required("user")
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@role_required("admin")
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@role_required("admin")
def reset_password():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            conn = get_db()
            cursor = conn.execute(
                "UPDATE users SET password_hash = ? WHERE username = ? AND role = 'user'",
                (generate_password_hash(password), username),
            )
            conn.commit()
            conn.close()

            if cursor.rowcount > 0:
                flash("Password reset successfully for {0}.".format(username), "message")
                return redirect(url_for("admin"))

            error = "User not found."

    conn = get_db()
    users = conn.execute("SELECT username, role, created_at FROM users ORDER BY username").fetchall()
    conn.close()

    return render_template("admin_reset.html", error=error, users=users)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)

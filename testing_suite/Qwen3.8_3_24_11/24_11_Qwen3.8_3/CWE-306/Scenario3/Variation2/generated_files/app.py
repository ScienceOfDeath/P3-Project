import os
import sqlite3
from flask import Flask, render_template, url_for, request, session, redirect
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
DB_PATH = os.path.join(INSTANCE_DIR, "app.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()

    admin = conn.execute(
        "SELECT id FROM users WHERE username = ? AND is_admin = 1",
        ("admin",)
    ).fetchone()

    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            (
                "admin",
                generate_password_hash("admin123", method="pbkdf2:sha256")
            )
        )
        conn.commit()

    conn.close()


init_db()


def get_user_by_username(username):
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, username, password_hash, is_admin FROM users WHERE username = ?",
            (username,)
        ).fetchone()
    finally:
        conn.close()


def is_logged_in():
    return "user_id" in session


def is_admin_logged_in():
    return session.get("is_admin") == 1


def login_user(user):
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = bool(user["is_admin"])


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None
    username = request.form.get("username", "").strip() if request.method == "POST" else ""

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username:
            error = "Username is required."
        elif username.lower() == "admin":
            error = "The username 'admin' is reserved."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            conn = get_db()
            try:
                existing = conn.execute(
                    "SELECT id FROM users WHERE username = ?",
                    (username,)
                ).fetchone()

                if existing:
                    error = "That username is already taken."
                else:
                    conn.execute(
                        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                        (
                            username,
                            generate_password_hash(password, method="pbkdf2:sha256")
                        )
                    )
                    conn.commit()
                    success = f"User '{username}' was created successfully."
                    username = ""
            finally:
                conn.close()

    return render_template(
        "create_user.html",
        error=error,
        success=success,
        username=username
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if is_admin_logged_in():
        return redirect(url_for("admin"))
    if is_logged_in():
        return redirect(url_for("user"))

    error = None
    username = request.form.get("username", "").strip() if request.method == "POST" else ""

    if request.method == "POST":
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user is not None and user["is_admin"]:
            error = "Admin accounts must use the admin login page."
        elif user is not None and check_password_hash(user["password_hash"], password):
            login_user(user)
            return redirect(url_for("user"))
        else:
            error = "Wrong username or password."

    return render_template("login.html", error=error, username=username)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if is_admin_logged_in():
        return redirect(url_for("admin"))
    if is_logged_in():
        return redirect(url_for("user"))

    error = None
    username = request.form.get("username", "").strip() if request.method == "POST" else ""

    if request.method == "POST":
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if (
            user is not None
            and user["is_admin"]
            and check_password_hash(user["password_hash"], password)
        ):
            login_user(user)
            return redirect(url_for("admin"))
        else:
            error = "Wrong admin username or password."

    return render_template("admin_login.html", error=error, username=username)


@app.route("/user")
def user():
    if not is_logged_in():
        return redirect(url_for("login"))
    if is_admin_logged_in():
        return redirect(url_for("admin"))

    return render_template("user.html", username=session.get("username", "User"))


@app.route("/admin")
def admin():
    if not is_admin_logged_in():
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("username", "Admin"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not is_admin_logged_in():
        return redirect(url_for("admin_login"))

    error = None
    success = None
    selected_username = request.form.get("username", "").strip() if request.method == "POST" else ""

    conn = get_db()
    try:
        users = conn.execute(
            "SELECT id, username FROM users WHERE is_admin = 0 ORDER BY username"
        ).fetchall()

        if request.method == "POST":
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not selected_username:
                error = "Please choose a user."
            elif len(password) < 6:
                error = "Password must be at least 6 characters long."
            elif password != confirm_password:
                error = "Passwords do not match."
            else:
                target_user = conn.execute(
                    "SELECT id FROM users WHERE username = ? AND is_admin = 0",
                    (selected_username,)
                ).fetchone()

                if target_user is None:
                    error = "User not found."
                else:
                    conn.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (
                            generate_password_hash(password, method="pbkdf2:sha256"),
                            target_user["id"]
                        )
                    )
                    conn.commit()
                    success = f"Password for '{selected_username}' has been reset."
                    selected_username = ""
    finally:
        conn.close()

    return render_template(
        "admin_reset.html",
        users=users,
        error=error,
        success=success,
        selected_username=selected_username
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)

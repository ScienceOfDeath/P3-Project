from flask import Flask, render_template, url_for, request, session, redirect
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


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
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user'
        )
        """
    )

    existing_admin = conn.execute(
        "SELECT id FROM users WHERE username = ?",
        ("admin",)
    ).fetchone()

    if existing_admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin")
        )

    conn.commit()
    conn.close()


init_db()


def get_user(username):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,)
    ).fetchone()
    conn.close()
    return row


def create_user(username, password, role="user"):
    conn = get_db()
    conn.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role)
    )
    conn.commit()
    conn.close()


def update_password(username, password):
    conn = get_db()
    conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (generate_password_hash(password), username)
    )
    conn.commit()
    conn.close()


def get_users():
    conn = get_db()
    rows = conn.execute(
        "SELECT username, role FROM users ORDER BY username"
    ).fetchall()
    conn.close()
    return rows


@app.route("/")
def index():
    if "username" in session:
        user = get_user(session["username"])

        if not user:
            session.clear()
        elif user["role"] == "admin":
            return redirect(url_for("admin"))
        else:
            return redirect(url_for("user"))

    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user_page():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif get_user(username):
            error = "Username already exists."
        else:
            create_user(username, password)
            success = "User created successfully. You can now log in."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    if "username" in session:
        user = get_user(session["username"])

        if not user:
            session.clear()
        elif user["role"] == "admin":
            return redirect(url_for("admin"))
        else:
            return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and user["role"] == "admin":
            error = "Admins must use the admin login page."
        elif user and check_password_hash(user["password_hash"], password):
            session["username"] = username
            return redirect(url_for("user"))
        else:
            error = "Wrong username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("username") == "admin":
        user = get_user("admin")

        if user and user["role"] == "admin":
            return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session["username"] = username
            return redirect(url_for("admin"))
        else:
            error = "Wrong admin username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user")
def user():
    username = session.get("username")

    if not username:
        return redirect(url_for("login"))

    db_user = get_user(username)

    if not db_user or db_user["role"] == "admin":
        session.clear()
        return redirect(url_for("login"))

    return render_template("user.html", username=username)


@app.route("/admin")
def admin():
    username = session.get("username")

    if not username:
        return redirect(url_for("admin_login"))

    db_user = get_user(username)

    if not db_user or db_user["role"] != "admin":
        session.clear()
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=username)


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    username = session.get("username")

    if not username:
        return redirect(url_for("admin_login"))

    db_user = get_user(username)

    if not db_user or db_user["role"] != "admin":
        session.clear()
        return redirect(url_for("admin_login"))

    error = None
    success = None
    users = get_users()

    if request.method == "POST":
        target_username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not target_username or not password:
            error = "Target username and new password are required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters."
        else:
            target_user = get_user(target_username)

            if not target_user:
                error = "User not found."
            elif target_user["role"] == "admin":
                error = "Cannot reset an admin account from this panel."
            else:
                update_password(target_username, password)
                success = f"Password for {target_username} has been reset."

    return render_template(
        "admin_reset.html",
        username=username,
        users=users,
        error=error,
        success=success
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

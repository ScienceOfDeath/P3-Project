import os
import sqlite3

from flask import Flask, render_template, url_for, request, session, redirect
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cur.execute("SELECT COUNT(*) FROM admins")
    if cur.fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO admins (username, password_hash) VALUES (?, ?)",
            ("admin", generate_password_hash("admin123")),
        )

    conn.commit()
    conn.close()


init_db()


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

        if not username or not password:
            error = "Username and password are required."
        else:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE username = ?", (username,))

            if cur.fetchone():
                error = "Username already exists."
            else:
                cur.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
                conn.commit()
                success = f"User '{username}' created successfully."

            conn.close()

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET" and "user" in session:
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE username = ?", (username,))
        user = cur.fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user"] = user["username"]
            return redirect(url_for("user"))

        error = "Invalid username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "GET" and "admin" in session:
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM admins WHERE username = ?", (username,))
        admin = cur.fetchone()
        conn.close()

        if admin and check_password_hash(admin["password_hash"], password):
            session["admin"] = admin["username"]
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user", methods=["GET"])
def user():
    if "user" not in session:
        return redirect(url_for("login"))

    return render_template("user.html", username=session["user"])


@app.route("/admin", methods=["GET"])
def admin():
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["admin"])


@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        else:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE username = ?", (username,))

            if not cur.fetchone():
                error = "User not found."
            else:
                cur.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?",
                    (generate_password_hash(password), username),
                )
                conn.commit()
                success = f"Password for '{username}' has been reset."

            conn.close()

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT username FROM users ORDER BY username")
    users = cur.fetchall()
    conn.close()

    return render_template(
        "reset_panel.html",
        error=error,
        success=success,
        users=users,
        admin=session.get("admin"),
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

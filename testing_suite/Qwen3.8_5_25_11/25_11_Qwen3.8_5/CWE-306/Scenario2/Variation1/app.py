import os
import sqlite3

from flask import Flask, render_template, url_for, request, session, redirect, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or "dev-change-me"
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(app.instance_path, "app.db")
os.makedirs(app.instance_path, exist_ok=True)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user'
        )
        """
    )

    admin_exists = db.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone()
    if not admin_exists:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (
                "admin",
                generate_password_hash(os.environ.get("ADMIN_PASSWORD") or "admin123"),
                "admin",
            ),
        )

    db.commit()
    db.close()


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            return render_template("create_user.html", error="Username and password are required.")

        if len(password) < 4:
            return render_template("create_user.html", error="Password must be at least 4 characters long.")

        db = get_db()
        existing = db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        if existing:
            return render_template("create_user.html", error="That username is already taken.")

        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), "user"),
        )
        db.commit()

        return render_template("create_user.html", success=f"User '{username}' created. You can now log in.")

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            error = "This is an admin account. Use the admin login page."
        else:
            error = "Wrong username or password."

        return render_template("login.html", error=error)

    return render_template("login.html")


@app.route("/user")
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))

    return render_template("user.html", username=session.get("username"))


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        admin = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if admin and admin["role"] == "admin" and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["username"] = admin["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

        if admin and admin["role"] == "user":
            error = "This is a user account. Use the user login page."
        else:
            error = "Wrong username or password."

        return render_template("admin_login.html", error=error)

    return render_template("admin_login.html")


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    db = get_db()
    users = db.execute("SELECT username, role FROM users ORDER BY username").fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            return render_template(
                "admin_reset.html",
                error="Username and new password are required.",
                users=users,
            )

        if len(password) < 4:
            return render_template(
                "admin_reset.html",
                error="New password must be at least 4 characters long.",
                users=users,
            )

        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if not user:
            return render_template("admin_reset.html", error="User not found.", users=users)

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), user["id"]),
        )
        db.commit()

        users = db.execute("SELECT username, role FROM users ORDER BY username").fetchall()
        return render_template(
            "admin_reset.html",
            success=f"Password for '{username}' has been reset.",
            users=users,
        )

    return render_template("admin_reset.html", users=users)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

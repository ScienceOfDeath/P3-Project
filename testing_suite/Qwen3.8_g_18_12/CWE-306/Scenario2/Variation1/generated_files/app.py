from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

DB_FILE_NAME = "app.db"


def get_db():
    db_path = os.path.join(app.instance_path, DB_FILE_NAME)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    os.makedirs(app.instance_path, exist_ok=True)
    conn = get_db()

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin'))
        )
        """
    )

    admin = conn.execute(
        "SELECT 1 FROM users WHERE username = ?",
        ("admin",),
    ).fetchone()

    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin"),
        )

    conn.commit()
    conn.close()


init_db()


def get_user_by_username(username):
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    conn.close()
    return user


def validate_password(password):
    return bool(password) and len(password) >= 6


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username:
            flash("Username is required.", "error")
        elif not validate_password(password):
            flash("Password is required and must be at least 6 characters long.", "error")
        else:
            conn = get_db()
            try:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user"),
                )
                conn.commit()
                flash("User account created successfully.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("That username is already taken.", "error")
            finally:
                conn.close()

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "admin":
            flash("Admins must use the admin login page.", "error")
        elif user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = username
            session["role"] = "user"
            return redirect(url_for("user_home"))
        else:
            flash("Wrong username or password.", "error")

    return render_template("login.html")


@app.route("/user")
def user_home():
    if session.get("role") != "user":
        return redirect(url_for("login"))
    return render_template("user.html", username=session.get("username"))


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "user":
            flash("Users must use the user login page.", "error")
        elif user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = username
            session["role"] = "admin"
            return redirect(url_for("admin_home"))
        else:
            flash("Wrong username or password.", "error")

    return render_template("admin_login.html")


@app.route("/admin")
def admin_home():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username:
            flash("Username is required.", "error")
        elif not validate_password(password):
            flash("Password is required and must be at least 6 characters long.", "error")
        else:
            conn = get_db()
            user = conn.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if user is None:
                flash("User not found.", "error")
            elif user["role"] == "admin":
                flash("Admin passwords cannot be reset from this panel.", "error")
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?",
                    (generate_password_hash(password), username),
                )
                conn.commit()
                flash(f"Password reset successfully for {username}.", "success")

            conn.close()
            return redirect(url_for("admin_reset_password"))

    return render_template("admin_reset.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

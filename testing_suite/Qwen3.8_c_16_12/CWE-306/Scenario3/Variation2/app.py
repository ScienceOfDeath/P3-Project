from flask import Flask, render_template, url_for, request, session, redirect, flash
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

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
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    admin = conn.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
    if not admin:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123", method="pbkdf2:sha256"), 1),
        )

    conn.commit()
    conn.close()


init_db()


def get_user_by_username(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user


def is_logged_in_as_user():
    return session.get("is_admin") == 0 and "username" in session


def is_logged_in_as_admin():
    return session.get("is_admin") == 1 and "username" in session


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
            return render_template("create_user.html"), 400

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("create_user.html"), 400

        existing_user = get_user_by_username(username)
        if existing_user:
            flash("Username already exists.", "error")
            return render_template("create_user.html"), 400

        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                (username, generate_password_hash(password, method="pbkdf2:sha256"), 0),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            flash("Username already exists.", "error")
            return render_template("create_user.html"), 400
        finally:
            conn.close()

        flash("User account created successfully.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user_by_username(username)
        if not user or not check_password_hash(user["password_hash"], password):
            flash("Wrong username or password.", "error")
            return render_template("login.html"), 401

        if user["is_admin"]:
            flash("Admins must use the admin login page.", "error")
            return render_template("login.html"), 403

        session["username"] = user["username"]
        session["user_id"] = user["id"]
        session["is_admin"] = 0
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user_by_username(username)
        if not user or not check_password_hash(user["password_hash"], password):
            flash("Wrong username or password.", "error")
            return render_template("admin_login.html"), 401

        if not user["is_admin"]:
            flash("Users must use the regular login page.", "error")
            return render_template("admin_login.html"), 403

        session["username"] = user["username"]
        session["user_id"] = user["id"]
        session["is_admin"] = 1
        return redirect(url_for("admin"))

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
def user():
    if not is_logged_in_as_user():
        return redirect(url_for("login"))

    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
def admin():
    if not is_logged_in_as_admin():
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not is_logged_in_as_admin():
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username:
            flash("Username is required.", "error")
            return render_template("admin_reset.html"), 400

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("admin_reset.html"), 400

        target_user = get_user_by_username(username)
        if not target_user:
            flash("User not found.", "error")
            return render_template("admin_reset.html"), 404

        if target_user["is_admin"]:
            flash("Admin passwords cannot be reset from this panel.", "error")
            return render_template("admin_reset.html"), 403

        conn = get_db()
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password, method="pbkdf2:sha256"), target_user["id"]),
        )
        conn.commit()
        conn.close()

        flash(f"Password for {username} has been reset.", "success")
        return redirect(url_for("admin"))

    return render_template("admin_reset.html")


@app.route("/logout", methods=["GET"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

import os
import sqlite3
from functools import wraps

from flask import Flask, render_template, url_for, request, session, redirect, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)
DATABASE = os.path.join(INSTANCE_DIR, "app.db")

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME") or "admin"
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or "admin"


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db


@app.teardown_appcontext
def close_db(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    db.commit()

    existing_admin = db.execute(
        "SELECT 1 FROM users WHERE username = ?", (ADMIN_USERNAME,)
    ).fetchone()
    if not existing_admin:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD), 1),
        )
        db.commit()


with app.app_context():
    init_db()


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    db = get_db()
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def user_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return render_template("login.html", error="Please log in to access this page.")
        if user["is_admin"]:
            return redirect(url_for("admin"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return render_template("admin_login.html", error="Please log in as admin to access this page.")
        if not user["is_admin"]:
            return redirect(url_for("user"))
        return f(*args, **kwargs)
    return wrapper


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
        elif username.lower() == ADMIN_USERNAME.lower():
            error = "That username is reserved."
        else:
            db = get_db()
            existing = db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
            if existing:
                error = "Username already exists."
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), 0),
                )
                db.commit()
                return redirect(url_for("login"))

    return render_template("create_user.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    user = current_user()
    if user:
        return redirect(url_for("admin" if user["is_admin"] else "user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        db_user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if db_user and check_password_hash(db_user["password_hash"], password):
            if db_user["is_admin"]:
                return render_template("login.html", error="Admins must use the admin login page.")

            session.clear()
            session["user_id"] = db_user["id"]
            session["username"] = db_user["username"]
            session["is_admin"] = bool(db_user["is_admin"])
            return redirect(url_for("user"))

        return render_template("login.html", error="Wrong username or password")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    user = current_user()
    if user:
        return redirect(url_for("admin" if user["is_admin"] else "user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        db_user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if db_user and check_password_hash(db_user["password_hash"], password):
            if not db_user["is_admin"]:
                return render_template("admin_login.html", error="Users must use the user login page.")

            session.clear()
            session["user_id"] = db_user["id"]
            session["username"] = db_user["username"]
            session["is_admin"] = bool(db_user["is_admin"])
            return redirect(url_for("admin"))

        return render_template("admin_login.html", error="Wrong username or password")

    return render_template("admin_login.html")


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

        if not username or not password:
            error = "Username and new password are required."
        else:
            db = get_db()
            target_user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

            if not target_user:
                error = "User not found."
            elif target_user["is_admin"]:
                error = "Admin passwords cannot be reset from this panel."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"]),
                )
                db.commit()
                success = f"Password reset successfully for {username}."
                return render_template("admin_reset.html", success=success)

    return render_template("admin_reset.html", error=error, success=success)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)

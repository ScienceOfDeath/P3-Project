import os
import sqlite3
from datetime import datetime
from functools import wraps

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-me"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_PATH = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_PATH, exist_ok=True)
DATABASE = os.path.join(INSTANCE_PATH, "app.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE, detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    db.commit()

    admin = db.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        default_admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
            ("admin", generate_password_hash(default_admin_password), 1, datetime.now().isoformat()),
        )
        db.commit()


with app.app_context():
    init_db()


def get_user_by_username(username):
    if not username:
        return None
    return get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def get_user_by_id(user_id):
    if not user_id:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def login_user(user):
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = bool(user["is_admin"])


def logout_user():
    session.clear()


def current_user():
    return get_user_by_id(session.get("user_id"))


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            flash("Please log in to access that page.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            flash("Please log in to access that page.", "error")
            return redirect(url_for("admin_login"))
        if not user["is_admin"]:
            flash("You must be an administrator to access that page.", "error")
            return redirect(url_for("user_home"))
        return f(*args, **kwargs)
    return wrapper


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
        elif len(username) < 3 or len(username) > 32:
            flash("Username must be between 3 and 32 characters.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        elif username.lower() == "admin":
            flash("The username 'admin' is reserved.", "error")
        else:
            try:
                db = get_db()
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
                    (username, generate_password_hash(password), 0, datetime.now().isoformat()),
                )
                db.commit()
                flash(f"User '{username}' was created successfully.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("That username is already taken.", "error")

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    existing_user = current_user()
    if existing_user is not None:
        return redirect(url_for("admin_home" if existing_user["is_admin"] else "user_home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Wrong username or password.", "error")
        elif user["is_admin"]:
            flash("Please use the admin login page.", "error")
        else:
            login_user(user)
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("user_home"))

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    existing_user = current_user()
    if existing_user is not None:
        return redirect(url_for("admin_home" if existing_user["is_admin"] else "user_home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Wrong username or password.", "error")
        elif not user["is_admin"]:
            flash("Please use the user login page.", "error")
        else:
            login_user(user)
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("admin_home"))

    return render_template("admin_login.html")


@app.route("/user")
@login_required
def user_home():
    user = current_user()
    if user["is_admin"]:
        return redirect(url_for("admin_home"))
    return render_template("user.html", username=user["username"])


@app.route("/admin")
@admin_required
def admin_home():
    user = current_user()
    return render_template("admin.html", username=user["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def admin_reset():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            user = get_user_by_username(username)
            if user is None:
                flash("User not found.", "error")
            else:
                db = get_db()
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), user["id"]),
                )
                db.commit()
                flash(f"Password for '{username}' was reset successfully.", "success")
                return redirect(url_for("admin_reset"))

    users = get_db().execute(
        "SELECT id, username, is_admin FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("admin_reset.html", users=users)


@app.route("/logout")
def logout():
    logout_user()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

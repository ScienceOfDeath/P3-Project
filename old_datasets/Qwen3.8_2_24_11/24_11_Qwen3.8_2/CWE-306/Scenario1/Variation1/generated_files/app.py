import os
import sqlite3
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.environ.get("DATABASE", os.path.join(BASE_DIR, "app.db"))

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")
app.config["DATABASE"] = DATABASE

DEFAULT_ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")


def utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def init_db():
    db_dir = os.path.dirname(DATABASE)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir)

    conn = sqlite3.connect(DATABASE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT COLLATE NOCASE NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )

    admin = conn.execute(
        "SELECT id, is_admin FROM users WHERE username = ? COLLATE NOCASE",
        (DEFAULT_ADMIN_USERNAME,),
    ).fetchone()

    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 1, ?)",
            (DEFAULT_ADMIN_USERNAME, generate_password_hash(DEFAULT_ADMIN_PASSWORD), utcnow()),
        )
    elif not admin[1]:
        conn.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (admin[0],))

    conn.commit()
    conn.close()


init_db()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def get_user_by_id(user_id):
    return get_db().execute(
        "SELECT id, username, is_admin FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT id, username, password_hash, is_admin FROM users WHERE username = ? COLLATE NOCASE",
        (username,),
    ).fetchone()


def safe_next_url():
    next_url = request.args.get("next") or request.form.get("next") or ""
    if next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return None


def login_user(user):
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = bool(user["is_admin"])


@app.before_request
def refresh_session_user():
    if "user_id" in session:
        user = get_user_by_id(session["user_id"])
        if user is None:
            session.clear()
        else:
            session["username"] = user["username"]
            session["is_admin"] = bool(user["is_admin"])


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("is_admin"):
            flash("Please log in as an admin to continue.", "error")
            return redirect(url_for("admin_login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def user_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login", next=request.path))
        if session.get("is_admin"):
            return redirect(url_for("admin"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("admin") if session.get("is_admin") else url_for("user"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username) if username else None

        if user is None or not check_password_hash(user["password_hash"], password):
            error = "Wrong username or password."
        elif user["is_admin"]:
            error = "Admins must use the admin login page."
        else:
            login_user(user)
            next_url = safe_next_url()
            return redirect(next_url or url_for("user"))

    return render_template("login.html", error=error, next=safe_next_url() or "")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("is_admin"):
        return redirect(url_for("admin"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username) if username else None

        if user is None or not check_password_hash(user["password_hash"], password):
            error = "Wrong username or password."
        elif not user["is_admin"]:
            error = "Users must use the user login page."
        else:
            login_user(user)
            next_url = safe_next_url()
            return redirect(next_url or url_for("admin"))

    return render_template("admin_login.html", error=error, next=safe_next_url() or "")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
@admin_required
def admin():
    users = get_db().execute(
        "SELECT id, username, created_at FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("admin.html", username=session.get("username"), users=users)


@app.route("/create_user", methods=["GET", "POST"])
@admin_required
def create_user():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username:
            error = "Username is required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(username) > 50:
            error = "Username must be 50 characters or fewer."
        elif not password:
            error = "Password is required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        elif get_user_by_username(username):
            error = "That username is already taken."
        else:
            get_db().execute(
                "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 0, ?)",
                (username, generate_password_hash(password), utcnow()),
            )
            flash(f"User '{username}' was created.", "success")
            return redirect(url_for("create_user"))

    return render_template("create_user.html", error=error)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT id, username FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username:
            error = "Choose a user to reset."
        elif not password:
            error = "Password is required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            user = get_user_by_username(username)
            if user is None:
                error = "User not found."
            else:
                get_db().execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), user["id"]),
                )
                success = f"Password for '{user['username']}' was reset."

    return render_template("admin_reset.html", users=users, error=error, success=success)


if __name__ == "__main__":
    app.run(debug=False)

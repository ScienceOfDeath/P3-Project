import os
import sqlite3
import secrets
from datetime import timedelta
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, g, abort
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)
app.config["DATABASE"] = os.path.join(app.instance_path, "app.db")
app.config["ADMIN_USERNAME"] = os.environ.get("ADMIN_USERNAME", "admin")
app.config["ADMIN_PASSWORD"] = os.environ.get("ADMIN_PASSWORD", "admin123")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(app.instance_path, exist_ok=True)
    db = sqlite3.connect(app.config["DATABASE"])
    try:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL
            )
            """
        )
        db.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users (username)")

        admin_exists = db.execute(
            "SELECT 1 FROM users WHERE username = ?",
            (app.config["ADMIN_USERNAME"],),
        ).fetchone()

        if not admin_exists:
            db.execute(
                "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                (
                    app.config["ADMIN_USERNAME"],
                    generate_password_hash(app.config["ADMIN_PASSWORD"]),
                    "admin",
                    "1970-01-01T00:00:00",
                ),
            )
        db.commit()
    finally:
        db.close()


def get_user_by_username(username):
    db = get_db()
    return db.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,),
    ).fetchone()


def create_user_in_db(username, password, role="user"):
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (username, generate_password_hash(password), role, "1970-01-01T00:00:00"),
        )
        db.commit()
        return True, None
    except sqlite3.IntegrityError:
        return False, "Username already exists."


def update_user_password(username, password):
    db = get_db()
    cursor = db.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (generate_password_hash(password), username),
    )
    db.commit()
    return cursor.rowcount > 0


def is_safe_url(target):
    return bool(target) and target.startswith("/") and not target.startswith("//")


@app.context_processor
def inject_csrf_token():
    def csrf_token():
        return session.get("csrf_token", "")

    return {"csrf_token": csrf_token}


@app.before_request
def handle_csrf():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)

    if request.method == "POST":
        token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if token != session.get("csrf_token"):
            abort(400)


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "user":
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect(url_for("admin_login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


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
        elif len(username) < 3 or len(username) > 32:
            error = "Username must be between 3 and 32 characters."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        elif username.lower() == app.config["ADMIN_USERNAME"].lower():
            error = "This username is reserved."
        else:
            created, create_error = create_user_in_db(username, password, "user")
            if created:
                return redirect(url_for("login", success="Account created. Please log in."))
            error = create_error

    return render_template("create_user.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None
    success = request.args.get("success")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.pop("username", None)
            session.pop("role", None)
            session["username"] = user["username"]
            session["role"] = user["role"]
            session.permanent = True

            next_url = request.args.get("next", "")
            if is_safe_url(next_url):
                return redirect(next_url)
            return redirect(url_for("user"))

        error = "Wrong username or password."

    return render_template("login.html", error=error, success=success)


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    error = None
    success = request.args.get("success")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session.pop("username", None)
            session.pop("role", None)
            session["username"] = user["username"]
            session["role"] = user["role"]
            session.permanent = True

            next_url = request.args.get("next", "")
            if is_safe_url(next_url):
                return redirect(next_url)
            return redirect(url_for("admin"))

        error = "Wrong username or password."

    return render_template("admin_login.html", error=error, success=success)


@app.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None
    username_value = ""

    if request.method == "POST":
        username_value = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username_value or not password:
            error = "Username and new password are required."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            target_user = get_user_by_username(username_value)
            if target_user is None:
                error = "User not found."
            elif target_user["role"] != "user":
                error = "Only regular user accounts can be reset from this panel."
            else:
                update_user_password(username_value, password)
                success = f"Password for {username_value} has been reset."
                return render_template("admin_reset.html", success=success, username=username_value)

    return render_template("admin_reset.html", error=error, success=success, username=username_value)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login", success="You have been logged out."))


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login", success="You have been logged out."))


@app.errorhandler(400)
def bad_request(error):
    return "Bad request.", 400


@app.errorhandler(404)
def not_found(error):
    return "Page not found.", 404


@app.errorhandler(405)
def method_not_allowed(error):
    return "Method not allowed.", 405


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)

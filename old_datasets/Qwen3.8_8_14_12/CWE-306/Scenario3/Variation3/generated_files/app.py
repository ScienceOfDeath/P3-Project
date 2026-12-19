from flask import Flask, render_template, url_for, request, session, redirect, g
import sqlite3
import os
import hashlib
import hmac
import secrets
import functools

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config["DATABASE"] = DATABASE


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(app.config["DATABASE"])
        db.row_factory = sqlite3.Row
    return db


@app.teardown_appcontext
def close_db(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    ).hex()
    return password_hash, salt


def verify_password(password, password_hash, salt):
    expected_hash, _ = hash_password(password, salt)
    return hmac.compare_digest(expected_hash, password_hash)


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    admin = db.execute("SELECT 1 FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        password_hash, salt = hash_password("admin123")
        db.execute(
            "INSERT INTO users (username, password_hash, salt, is_admin) VALUES (?, ?, ?, 1)",
            ("admin", password_hash, salt)
        )
    db.commit()


with app.app_context():
    init_db()


def login_required(f):
    @functools.wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @functools.wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("admin_login"))
        if not session.get("is_admin"):
            return redirect(url_for("user"))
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

        if not username or not password or not confirm_password:
            return render_template("create_user.html", error="All fields are required.")
        if username.lower() == "admin":
            return render_template("create_user.html", error="The username 'admin' is reserved.")
        if len(password) < 6:
            return render_template("create_user.html", error="Password must be at least 6 characters long.")
        if password != confirm_password:
            return render_template("create_user.html", error="Passwords do not match.")

        db = get_db()
        existing = db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        if existing:
            return render_template("create_user.html", error="Username already exists.")

        password_hash, salt = hash_password(password)
        db.execute(
            "INSERT INTO users (username, password_hash, salt, is_admin) VALUES (?, ?, ?, 0)",
            (username, password_hash, salt)
        )
        db.commit()
        return redirect(url_for("login", success="User account created successfully."))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    success = request.args.get("success")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ? AND is_admin = 0",
            (username,)
        ).fetchone()

        if user is not None and verify_password(password, user["password_hash"], user["salt"]):
            session.clear()
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            session["is_admin"] = False
            return redirect(url_for("user"))

        error = "Wrong username or password."

    return render_template("login.html", error=error, success=success)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ? AND is_admin = 1",
            (username,)
        ).fetchone()

        if user is not None and verify_password(password, user["password_hash"], user["salt"]):
            session.clear()
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            session["is_admin"] = True
            return redirect(url_for("admin"))

        error = "Wrong username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user")
@login_required
def user():
    if session.get("is_admin"):
        return redirect(url_for("admin"))
    return render_template("user.html", username=session["username"])


@app.route("/admin")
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
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password or not confirm_password:
            error = "All fields are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            if target_user is None:
                error = "User not found."
            else:
                password_hash, salt = hash_password(password)
                db.execute(
                    "UPDATE users SET password_hash = ?, salt = ? WHERE username = ?",
                    (password_hash, salt, username)
                )
                db.commit()
                success = f"Password for {username} was reset successfully."

    return render_template("admin_reset.html", error=error, success=success)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)

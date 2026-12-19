import os
import sqlite3
import secrets
import functools
from datetime import datetime, timezone

from flask import Flask, render_template, request, redirect, url_for, session, g, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")
DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(DATABASE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            key TEXT UNIQUE NOT NULL,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            last_used_at TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    conn.commit()
    conn.close()


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def generate_api_key_value():
    return "sk_live_" + secrets.token_hex(24)


def generate_and_store_api_key(user_id, label=None):
    """
    Generate a new API key for a user and store it in the database.
    Any previously active key for the user is deactivated.
    """
    db = get_db()

    key = generate_api_key_value()
    while db.execute("SELECT 1 FROM api_keys WHERE key = ?", (key,)).fetchone():
        key = generate_api_key_value()

    db.execute(
        "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
        (user_id,),
    )

    db.execute(
        """
        INSERT INTO api_keys (user_id, key, label, is_active, created_at)
        VALUES (?, ?, ?, 1, ?)
        """,
        (user_id, key, label or "", utcnow()),
    )
    db.commit()
    return key


def get_active_api_key(user_id):
    db = get_db()
    row = db.execute(
        """
        SELECT key
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()
    return row["key"] if row else None


def login_required(view_function):
    @functools.wraps(view_function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access that page.", "warning")
            return redirect(url_for("login"))
        return view_function(*args, **kwargs)

    return wrapper


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    errors = []
    form = {"username": "", "email": ""}

    if request.method == "POST":
        form = request.form
        username = form.get("username", "").strip()
        email = form.get("email", "").strip().lower()
        password = form.get("password", "")

        if not username:
            errors.append("Username is required.")
        if not email:
            errors.append("Email is required.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if not errors:
            db = get_db()
            existing = db.execute(
                "SELECT 1 FROM users WHERE username = ? OR email = ?",
                (username, email),
            ).fetchone()

            if existing:
                errors.append("A user with that username or email already exists.")
            else:
                db.execute(
                    "INSERT INTO users (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), utcnow()),
                )
                db.commit()

                user = db.execute(
                    "SELECT id, username FROM users WHERE username = ?",
                    (username,),
                ).fetchone()

                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                flash("Account created successfully.", "success")
                return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup", errors=errors, form=form)


@app.route("/login", methods=["POST", "GET"])
def login():
    errors = []
    form = {"username": ""}

    if request.method == "POST":
        form = request.form
        username = form.get("username", "").strip()
        password = form.get("password", "")

        if not username or not password:
            errors.append("Username and password are required.")
        else:
            db = get_db()
            user = db.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                flash("Logged in successfully.", "success")
                return redirect(url_for("dashboard"))

            errors.append("Invalid username or password.")

    return render_template("login.html", mode="login", errors=errors, form=form)


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/dashboard")
@login_required
def dashboard():
    api_key = get_active_api_key(session["user_id"])
    return render_template(
        "dashboard.html",
        api_key=api_key,
        username=session.get("username"),
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip() or None
    generate_and_store_api_key(session["user_id"], label)
    flash("New API key generated successfully.", "success")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    app.run(debug=True)

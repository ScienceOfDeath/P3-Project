from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
import secrets
import datetime
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            key TEXT NOT NULL UNIQUE,
            label TEXT,
            created_at TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    db.commit()
    db.close()


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def generate_api_key_token():
    return f"ak_{secrets.token_urlsafe(32)}"


def create_api_key(user_id, label=None):
    db = get_db()
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    label = label.strip() if label and label.strip() else None
    key = generate_api_key_token()

    cur = db.execute(
        "INSERT INTO api_keys (user_id, key, label, created_at, is_active) VALUES (?, ?, ?, ?, 1)",
        (user_id, key, label, now),
    )
    new_key_id = cur.lastrowid

    db.execute(
        "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND id != ?",
        (user_id, new_key_id),
    )
    db.commit()

    return key


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("Username, email, and password are required.", "error")
            return render_template("login.html", mode="signup")

        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return render_template("login.html", mode="signup")

        db = get_db()
        existing = db.execute(
            "SELECT id FROM users WHERE username = ? OR email = ?",
            (username, email),
        ).fetchone()

        if existing:
            flash("Username or email is already registered.", "error")
            return render_template("login.html", mode="signup")

        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        cur = db.execute(
            "INSERT INTO users (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (username, email, generate_password_hash(password), now),
        )
        db.commit()

        session.clear()
        session["user_id"] = cur.lastrowid
        session["username"] = username
        flash("Account created successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            flash("Logged in successfully.", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid username or password.", "error")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    db = get_db()
    user = db.execute(
        "SELECT id, username, email, created_at FROM users WHERE id = ?",
        (session["user_id"],),
    ).fetchone()
    return render_template("user.html", user=user)


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    api_key = db.execute(
        """
        SELECT key, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (session["user_id"],),
    ).fetchone()
    return render_template("dashboard.html", api_key=api_key)


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "")
    create_api_key(session["user_id"], label)
    flash("New API key generated successfully.", "success")
    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run()

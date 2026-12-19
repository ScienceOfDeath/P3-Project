import os
import sqlite3
import secrets
import functools
from datetime import datetime, timezone

from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
DB_PATH = os.environ.get("DATABASE_PATH", "app.db")


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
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
            label TEXT,
            api_key TEXT NOT NULL,
            created_at TEXT NOT NULL,
            revoked_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys (user_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_api_keys_revoked_at ON api_keys (revoked_at)")
    db.commit()
    db.close()


def generate_api_key(user_id, label=None):
    """Generate a new API key for a user and store it in the database."""
    api_key = "sk_live_" + secrets.token_urlsafe(32)
    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO api_keys (user_id, label, api_key, created_at, revoked_at)
        VALUES (?, ?, ?, ?, NULL)
        """,
        (user_id, label, api_key, utcnow()),
    )
    db.commit()
    return api_key, cursor.lastrowid


def get_current_user():
    if "user_id" not in session:
        return None
    db = get_db()
    return db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()


def login_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        user = get_current_user()
        if user is None:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        g.user = user
        return view(*args, **kwargs)

    return wrapped_view


def safe_redirect(target):
    if target and target.startswith("/") and not target.startswith("//"):
        return redirect(target)
    return redirect(url_for("dashboard"))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        errors = []
        if not username:
            errors.append("Username is required.")
        if not email:
            errors.append("Email is required.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if not errors:
            db = get_db()
            existing = db.execute(
                "SELECT id FROM users WHERE username = ? OR email = ?",
                (username, email),
            ).fetchone()
            if existing:
                errors.append("That username or email is already registered.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("login.html", mode="signup")

        db = get_db()
        cursor = db.execute(
            """
            INSERT INTO users (username, email, password_hash, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (username, email, generate_password_hash(password), utcnow()),
        )
        db.commit()

        session["user_id"] = cursor.lastrowid
        flash("Account created successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "error")
            return render_template("login.html", mode="login")

        session["user_id"] = user["id"]
        flash("Logged in successfully.", "success")
        return safe_redirect(request.values.get("next"))

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.user)


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    key_row = db.execute(
        """
        SELECT *
        FROM api_keys
        WHERE user_id = ? AND revoked_at IS NULL
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (g.user["id"],),
    ).fetchone()

    api_key = key_row["api_key"] if key_row else None
    return render_template("dashboard.html", api_key=api_key, user=g.user)


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key_route():
    label = request.form.get("key_label", "").strip() or None
    key, key_id = generate_api_key(g.user["id"], label)
    flash(f"New API key generated (id {key_id}). Keep it safe.", "success")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run(debug=False)

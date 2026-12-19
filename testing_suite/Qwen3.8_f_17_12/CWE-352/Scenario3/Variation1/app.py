import os
import sqlite3
import secrets
import hashlib
import hmac
from datetime import datetime
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, g

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")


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
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            api_key TEXT UNIQUE NOT NULL,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id)
        );
        """
    )
    conn.commit()
    conn.close()


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)

    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    )

    return f"{salt}:{digest.hex()}"


def verify_password(password, stored_hash):
    try:
        salt, expected = stored_hash.split(":", 1)
    except (AttributeError, ValueError):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    ).hex()

    return hmac.compare_digest(actual, expected)


def generate_api_key():
    return f"sk_live_{secrets.token_urlsafe(32)}"


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not username or not email or len(password) < 8:
            error = "Username, email, and a password of at least 8 characters are required."
        else:
            db = get_db()
            existing = db.execute(
                "SELECT id FROM users WHERE username = ? OR email = ?",
                (username, email)
            ).fetchone()

            if existing:
                error = "Username or email is already in use."
            else:
                db.execute(
                    "INSERT INTO users (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (username, email, hash_password(password), datetime.utcnow().isoformat())
                )
                db.commit()
                return redirect(url_for("login"))

    return render_template("login.html", mode="signup", error=error)


@app.route("/login", methods=["POST", "GET"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if user and verify_password(password, user["password_hash"]):
            session["user_id"] = user["id"]

            next_page = request.args.get("next")
            if next_page and next_page.startswith("/"):
                return redirect(next_page)

            return redirect(url_for("dashboard"))

        error = "Invalid username or password."

    return render_template("login.html", mode="login", error=error)


@app.route("/logout")
def logout():
    session.pop("user_id", None)
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()

    key_row = db.execute(
        """
        SELECT api_key, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],)
    ).fetchone()

    return render_template(
        "dashboard.html",
        api_key=key_row["api_key"] if key_row else None,
        key_label=key_row["label"] if key_row else None,
        key_created_at=key_row["created_at"] if key_row else None
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def api_key_generate():
    db = get_db()

    label = request.form.get("key_label", "").strip() or None
    new_key = generate_api_key()

    db.execute(
        "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
        (session["user_id"],)
    )

    db.execute(
        """
        INSERT INTO api_keys (user_id, api_key, label, is_active, created_at)
        VALUES (?, ?, ?, 1, ?)
        """,
        (session["user_id"], new_key, label, datetime.utcnow().isoformat())
    )

    db.commit()

    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run()

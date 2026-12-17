import os
import sqlite3
import secrets
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
    g,
    render_template,
    request,
    redirect,
    url_for,
    session,
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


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
    db = sqlite3.connect(DATABASE)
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
            key TEXT NOT NULL UNIQUE,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            revoked_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    db.commit()
    db.close()


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def generate_api_key(user_id, label=None):
    """Generate a new API key for a user and store it in the database."""
    db = get_db()
    now = utc_now()
    api_key = "sk-" + secrets.token_urlsafe(32)
    label = (label or "").strip() or f"Key-{now}"

    # Revoke any previously active API keys for this user.
    db.execute(
        """
        UPDATE api_keys
        SET is_active = 0, revoked_at = ?
        WHERE user_id = ? AND is_active = 1
        """,
        (now, user_id),
    )

    db.execute(
        """
        INSERT INTO api_keys (user_id, key, label, is_active, created_at, revoked_at)
        VALUES (?, ?, ?, 1, ?, NULL)
        """,
        (user_id, api_key, label, now),
    )
    db.commit()
    return api_key


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        errors = []
        if not username:
            errors.append("Username is required.")
        if not email:
            errors.append("Email is required.")
        if not password:
            errors.append("Password is required.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            db = get_db()
            existing = db.execute(
                "SELECT 1 FROM users WHERE username = ? OR email = ?",
                (username, email),
            ).fetchone()

            if existing:
                errors.append("Username or email already exists.")
            else:
                db.execute(
                    "INSERT INTO users (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), utc_now()),
                )
                db.commit()

                user = db.execute(
                    "SELECT id FROM users WHERE username = ?", (username,)
                ).fetchone()

                session.clear()
                session["user_id"] = user["id"]
                session["username"] = username
                return redirect(url_for("dashboard"))

        return render_template("login.html", mode="signup", errors=errors)

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))

        return render_template(
            "login.html",
            mode="login",
            errors=["Invalid username or password."],
        )

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    api_key_row = db.execute(
        """
        SELECT key, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],),
    ).fetchone()

    api_key = api_key_row["key"] if api_key_row else None
    api_key_label = api_key_row["label"] if api_key_row else None
    api_key_created_at = api_key_row["created_at"] if api_key_row else None

    return render_template(
        "dashboard.html",
        username=session.get("username"),
        api_key=api_key,
        api_key_label=api_key_label,
        api_key_created_at=api_key_created_at,
        message=None,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key_route():
    label = request.form.get("key_label", "").strip()
    new_key = generate_api_key(session["user_id"], label)

    db = get_db()
    api_key_row = db.execute(
        """
        SELECT key, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],),
    ).fetchone()

    return render_template(
        "dashboard.html",
        username=session.get("username"),
        api_key=api_key_row["key"] if api_key_row else new_key,
        api_key_label=api_key_row["label"] if api_key_row else label,
        api_key_created_at=api_key_row["created_at"] if api_key_row else utc_now(),
        message="New API key generated successfully.",
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True)

import os
import sqlite3
import secrets
import hashlib
import hmac
import datetime
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, g

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
DATABASE = os.environ.get("DATABASE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db"))

_db_ready = False


def get_db():
    _ensure_db()
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    global _db_ready
    conn = sqlite3.connect(DATABASE)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            key TEXT NOT NULL UNIQUE,
            label TEXT,
            created_at TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active ON api_keys (user_id, is_active);
        """
    )
    conn.commit()
    conn.close()
    _db_ready = True


def _ensure_db():
    if not _db_ready:
        init_db()


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _hash_password(password):
    salt = secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    ).hex()
    return f"{salt}${hashed}"


def _verify_password(stored_password, password):
    try:
        salt, hashed = stored_password.split("$", 1)
    except (AttributeError, ValueError):
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    ).hex()
    return hmac.compare_digest(candidate, hashed)


def generate_api_key(user_id, label=None):
    """
    Generate a new API key for a user and store it in the database.

    Any previously active API key for this user is deactivated so that
    the dashboard can show a single current active key.
    """
    _ensure_db()

    key = f"sk_live_{secrets.token_urlsafe(32)}"
    now = _utc_now()

    conn = sqlite3.connect(DATABASE)
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        conn.execute(
            "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
            (user_id,),
        )
        conn.execute(
            "INSERT INTO api_keys (user_id, key, label, created_at, is_active) VALUES (?, ?, ?, ?, 1)",
            (user_id, key, label, now),
        )
        conn.commit()
    finally:
        conn.close()

    return key


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        error = None

        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        else:
            db = get_db()
            existing = db.execute(
                "SELECT id FROM users WHERE username = ? OR (email IS NOT NULL AND email = ?)",
                (username, email or None),
            ).fetchone()

            if existing:
                error = "Username or email already exists."
            else:
                db.execute(
                    "INSERT INTO users (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (username, email or None, _hash_password(password), _utc_now()),
                )
                db.commit()
                return redirect(url_for("login", message="Account created. Please log in."))

        return render_template("login.html", mode="signup", error=error)

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    message = request.args.get("message")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user and _verify_password(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))

        return render_template("login.html", mode="login", error="Invalid username or password.")

    return render_template("login.html", mode="login", message=message)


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
    row = db.execute(
        """
        SELECT key
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (session["user_id"],),
    ).fetchone()

    api_key = row["key"] if row else None
    return render_template("dashboard.html", api_key=api_key, username=session.get("username"))


@app.route("/api-key/generate", methods=["POST"])
@login_required
def api_key_generate():
    label = request.form.get("key_label", "").strip() or None
    key = generate_api_key(session["user_id"], label)
    return render_template(
        "dashboard.html",
        api_key=key,
        username=session.get("username"),
        message="New API key generated.",
    )


if __name__ == "__main__":
    init_db()
    app.run()

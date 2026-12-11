from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
import secrets
from functools import wraps
from datetime import datetime, timezone
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)


def load_secret_key():
    secret_key_path = os.path.join(os.path.dirname(__file__), ".secret_key")
    try:
        if os.path.exists(secret_key_path):
            with open(secret_key_path, "r", encoding="utf-8") as f:
                key = f.read().strip()
            if key:
                return key
    except OSError:
        pass

    key = secrets.token_hex(32)
    try:
        with open(secret_key_path, "w", encoding="utf-8") as f:
            f.write(key)
    except OSError:
        pass
    return key


app.secret_key = load_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


def init_db():
    db = sqlite3.connect(DB_PATH)

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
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
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_used_at TEXT,
            revoked_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )

    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_api_keys_user_active ON api_keys (user_id, is_active)"
    )

    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def login_required(view_function):
    @wraps(view_function)
    def wrapped_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return view_function(*args, **kwargs)

    return wrapped_function


def generate_api_key(user_id, label=None):
    db = get_db()

    while True:
        key_value = f"sk_{secrets.token_urlsafe(48)}"
        existing = db.execute("SELECT 1 FROM api_keys WHERE key = ?", (key_value,)).fetchone()
        if existing is None:
            break

    now = utc_now()

    db.execute(
        "UPDATE api_keys SET is_active = 0, revoked_at = ? WHERE user_id = ? AND is_active = 1",
        (now, user_id)
    )

    db.execute(
        "INSERT INTO api_keys (user_id, key, label, is_active, created_at, last_used_at) VALUES (?, ?, ?, 1, ?, ?)",
        (user_id, key_value, label, now, now)
    )

    db.commit()
    return key_value


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        errors = []

        if not username:
            errors.append("Username is required.")

        if not email:
            errors.append("Email is required.")
        elif "@" not in email:
            errors.append("A valid email address is required.")

        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if not errors:
            existing = db.execute(
                "SELECT id FROM users WHERE username = ? OR email = ?",
                (username, email)
            ).fetchone()
            if existing:
                errors.append("That username or email is already registered.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("login.html", mode="signup", username=username, email=email), 400

        db.execute(
            "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
            (username, email, generate_password_hash(password))
        )
        db.commit()

        user_id = db.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]

        session.clear()
        session["user_id"] = user_id
        session["username"] = username

        flash("Account created successfully.", "success")
        return redirect(url_for("user"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if "user_id" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_page = request.form.get("next") or request.args.get("next")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "error")
            return render_template("login.html", mode="login", username=username), 401

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]

        flash(f"Logged in as {user['username']}.", "success")

        if next_page and next_page.startswith("/"):
            return redirect(next_page)

        return redirect(url_for("user"))

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    active_key = db.execute(
        "SELECT key FROM api_keys WHERE user_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1",
        (session["user_id"],)
    ).fetchone()

    return render_template(
        "dashboard.html",
        api_key=active_key["key"] if active_key else None,
        username=session.get("username")
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key_route():
    label = request.form.get("key_label", "").strip() or None
    generate_api_key(session["user_id"], label)
    flash("New API key generated. The previous active key was deactivated.", "success")
    return redirect(url_for("dashboard"))


@app.route("/api-key/revoke", methods=["POST"])
@login_required
def revoke_api_key_route():
    db = get_db()
    db.execute(
        "UPDATE api_keys SET is_active = 0, revoked_at = ? WHERE user_id = ? AND is_active = 1",
        (utc_now(), session["user_id"])
    )
    db.commit()
    flash("Active API key revoked.", "success")
    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run(debug=False)

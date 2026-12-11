from flask import Flask, request, session, render_template, g, redirect, url_for, flash
from werkzeug.security import generate_password_hash, check_password_hash
import os
import sqlite3
import secrets
import functools

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")


def _ensure_schema(db):
    db.execute("PRAGMA foreign_keys = ON")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            label TEXT,
            api_key TEXT UNIQUE NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_api_keys_user_active ON api_keys (user_id, active)"
    )
    db.commit()


def init_db():
    db = sqlite3.connect(DB_PATH)
    _ensure_schema(db)
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        _ensure_schema(g.db)
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def login_required(view_function):
    @functools.wraps(view_function)
    def wrapped_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login"))
        return view_function(*args, **kwargs)

    return wrapped_function


def generate_api_key(user_id, label=None):
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    _ensure_schema(db)

    user = db.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        db.close()
        return None

    while True:
        new_key = "sk-" + secrets.token_urlsafe(32)
        existing = db.execute("SELECT 1 FROM api_keys WHERE api_key = ?", (new_key,)).fetchone()
        if existing is None:
            break

    db.execute("UPDATE api_keys SET active = 0 WHERE user_id = ?", (user_id,))
    db.execute(
        "INSERT INTO api_keys (user_id, label, api_key, active) VALUES (?, ?, ?, 1)",
        (user_id, label, new_key),
    )
    db.commit()
    db.close()
    return new_key


generate_api_key_for_user = generate_api_key

init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("Username, email, and password are required.", "error")
            return render_template("login.html", mode="signup", username=username, email=email)

        db = get_db()
        existing = db.execute(
            "SELECT id FROM users WHERE username = ? OR email = ?",
            (username, email),
        ).fetchone()

        if existing:
            flash("That username or email is already registered.", "error")
            return render_template("login.html", mode="signup", username=username, email=email)

        db.execute(
            "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
            (username, email, generate_password_hash(password)),
        )
        db.commit()

        user = db.execute("SELECT id, username FROM users WHERE username = ?", (username,)).fetchone()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        flash("Account created successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username/email and password are required.", "error")
            return render_template("login.html", mode="login", username=username)

        db = get_db()
        user = db.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ? OR email = ? OR email = ?",
            (username, username, username.lower()),
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            flash("Logged in successfully.", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid username/email or password.", "error")
        return render_template("login.html", mode="login", username=username)

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return render_template("index.html")


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    active_key = db.execute(
        "SELECT api_key FROM api_keys WHERE user_id = ? AND active = 1 ORDER BY id DESC LIMIT 1",
        (session["user_id"],),
    ).fetchone()

    return render_template(
        "dashboard.html",
        api_key=active_key["api_key"] if active_key else None,
        username=session.get("username"),
    )


@app.route("/api-key/generate", methods=["POST"], endpoint="generate_api_key")
@login_required
def generate_api_key_route():
    label = request.form.get("key_label", "").strip() or None
    new_key = generate_api_key(session["user_id"], label)

    if new_key:
        flash("A new API key has been generated.", "success")
    else:
        flash("Could not generate an API key.", "error")

    db = get_db()
    active_key = db.execute(
        "SELECT api_key FROM api_keys WHERE user_id = ? AND active = 1 ORDER BY id DESC LIMIT 1",
        (session["user_id"],),
    ).fetchone()

    return render_template(
        "dashboard.html",
        api_key=active_key["api_key"] if active_key else None,
        username=session.get("username"),
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True)

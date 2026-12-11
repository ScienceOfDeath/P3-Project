import os
import sqlite3
import secrets
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")
DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            api_key TEXT NOT NULL UNIQUE,
            label TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            is_active INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    db.commit()
    db.close()


init_db()


def login_required(view_function):
    @wraps(view_function)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view_function(*args, **kwargs)

    return wrapped_view


def generate_api_key_value():
    return "ak_" + secrets.token_urlsafe(32)


def create_api_key(user_id, label=""):
    db = get_db()
    while True:
        api_key = generate_api_key_value()
        existing = db.execute("SELECT id FROM api_keys WHERE api_key = ?", (api_key,)).fetchone()
        if existing is None:
            break

    db.execute("UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1", (user_id,))
    db.execute(
        """
        INSERT INTO api_keys (user_id, api_key, label, created_at, is_active)
        VALUES (?, ?, ?, datetime('now'), 1)
        """,
        (user_id, api_key, label),
    )
    db.commit()
    db.close()
    return api_key


def get_active_api_key(user_id):
    db = get_db()
    row = db.execute(
        """
        SELECT api_key
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()
    db.close()
    return row["api_key"] if row else None


def get_api_keys(user_id, limit=10):
    db = get_db()
    rows = db.execute(
        """
        SELECT label, api_key, created_at, is_active
        FROM api_keys
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (user_id, limit),
    ).fetchall()
    db.close()
    return rows


def get_user_by_username(username):
    db = get_db()
    row = db.execute(
        "SELECT id, username, password_hash FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    db.close()
    return row


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            return render_template("login.html", mode="signup", error="Username and password are required.")
        if len(password) < 6:
            return render_template("login.html", mode="signup", error="Password must be at least 6 characters long.")

        if get_user_by_username(username):
            return render_template("login.html", mode="signup", error="Username already exists.")

        db = get_db()
        db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (username, generate_password_hash(password)),
        )
        db.commit()
        user = db.execute("SELECT id, username FROM users WHERE username = ?", (username,)).fetchone()
        db.close()

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            return render_template("login.html", mode="login", error="Username and password are required.")

        user = get_user_by_username(username)
        if user is None or not check_password_hash(user["password_hash"], password):
            return render_template("login.html", mode="login", error="Invalid username or password.")

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/dashboard")
@login_required
def dashboard():
    user_id = session["user_id"]
    api_key = get_active_api_key(user_id)
    keys = get_api_keys(user_id)
    return render_template("dashboard.html", api_key=api_key, keys=keys, username=session.get("username"))


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    user_id = session["user_id"]
    label = request.form.get("key_label", "").strip()
    create_api_key(user_id, label)

    api_key = get_active_api_key(user_id)
    keys = get_api_keys(user_id)
    return render_template(
        "dashboard.html",
        api_key=api_key,
        keys=keys,
        username=session.get("username"),
        message="New API key generated successfully.",
    )


if __name__ == "__main__":
    app.run()

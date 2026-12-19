import os
import sqlite3
import secrets
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production"),
    DATABASE=os.environ.get("DATABASE", "app.db"),
)


def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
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
            key_label TEXT,
            token TEXT UNIQUE NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
        """
    )
    conn.commit()
    conn.close()


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def generate_new_api_key(user_id, key_label=None):
    token = "sk-" + secrets.token_hex(32)
    now = utc_now()

    conn = get_db()
    conn.execute(
        "UPDATE api_keys SET active = 0 WHERE user_id = ? AND active = 1",
        (user_id,),
    )
    conn.execute(
        "INSERT INTO api_keys (user_id, key_label, token, active, created_at) VALUES (?, ?, ?, 1, ?)",
        (user_id, key_label, token, now),
    )
    conn.commit()
    conn.close()

    return token


def get_active_api_key(user_id):
    conn = get_db()
    key = conn.execute(
        """
        SELECT *
        FROM api_keys
        WHERE user_id = ? AND active = 1
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()
    conn.close()
    return key


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return user


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user = get_current_user()
        if not user:
            session.clear()
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            return render_template(
                "login.html",
                mode="signup",
                error="Username and password are required.",
            )

        conn = get_db()
        existing_user = conn.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if existing_user:
            conn.close()
            return render_template(
                "login.html",
                mode="signup",
                error="Username is already taken.",
            )

        cur = conn.execute(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), utc_now()),
        )
        conn.commit()
        user_id = cur.lastrowid
        conn.close()

        session["user_id"] = user_id
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            return render_template(
                "login.html",
                mode="login",
                error="Username and password are required.",
            )

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        conn.close()

        if not user or not check_password_hash(user["password_hash"], password):
            return render_template(
                "login.html",
                mode="login",
                error="Invalid username or password.",
            )

        session["user_id"] = user["id"]
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    current_user = get_current_user()
    return render_template("user.html", user=current_user)


@app.route("/dashboard")
@login_required
def dashboard():
    current_user = get_current_user()
    active_key = get_active_api_key(current_user["id"])

    return render_template(
        "dashboard.html",
        user=current_user,
        api_key=active_key["token"] if active_key else None,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    current_user = get_current_user()
    key_label = request.form.get("key_label", "").strip() or None

    generate_new_api_key(current_user["id"], key_label)

    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run()

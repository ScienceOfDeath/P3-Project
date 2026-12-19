import os
import sqlite3
import secrets
from functools import wraps

from flask import Flask, g, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


app.teardown_appcontext(close_db)


def init_db():
    conn = sqlite3.connect(DATABASE)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL COLLATE NOCASE,
            email TEXT UNIQUE NOT NULL COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            label TEXT,
            api_key TEXT UNIQUE NOT NULL,
            key_prefix TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            last_used_at TEXT,
            revoked_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys (user_id);
        CREATE INDEX IF NOT EXISTS idx_api_keys_api_key ON api_keys (api_key);
        """
    )
    conn.commit()
    conn.close()


def safe_next_url(next_url):
    if not next_url or next_url.startswith("//") or "://" in next_url:
        return url_for("dashboard")
    if not next_url.startswith("/"):
        return url_for("dashboard")
    return next_url


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            next_url = request.path
            if next_url == url_for("generate_api_key_route"):
                next_url = url_for("dashboard")
            return redirect(url_for("login", next=next_url))
        return view(*args, **kwargs)
    return wrapped_view


def generate_api_key(user_id, label=None):
    api_key = "sk-" + secrets.token_urlsafe(32)
    key_prefix = api_key[:10]

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        conn.execute(
            "INSERT INTO api_keys (user_id, label, api_key, key_prefix) VALUES (?, ?, ?, ?)",
            (user_id, label, api_key, key_prefix)
        )
        conn.commit()
    finally:
        conn.close()

    return api_key


def get_user_by_api_key(api_key):
    if not api_key:
        return None

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        return conn.execute(
            """
            SELECT u.id AS id, u.username AS username, u.email AS email
            FROM api_keys k
            JOIN users u ON u.id = k.user_id
            WHERE k.api_key = ? AND k.revoked_at IS NULL
            """,
            (api_key,)
        ).fetchone()
    finally:
        conn.close()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    errors = []

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username:
            errors.append("Username is required.")
        if not email or "@" not in email:
            errors.append("A valid email address is required.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Password and confirmation password do not match.")

        if not errors:
            db = get_db()
            existing_user = db.execute(
                "SELECT id FROM users WHERE username = ? OR email = ?",
                (username, email)
            ).fetchone()

            if existing_user:
                errors.append("Username or email is already registered.")
            else:
                try:
                    cursor = db.execute(
                        "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password))
                    )
                    db.commit()

                    session.clear()
                    session["user_id"] = cursor.lastrowid
                    session["username"] = username

                    flash("Account created successfully. Welcome, " + username + "!", "success")
                    return redirect(url_for("dashboard"))
                except sqlite3.IntegrityError:
                    errors.append("Username or email is already registered.")

    return render_template("login.html", mode="signup", errors=errors)


@app.route("/login", methods=["GET", "POST"])
def login():
    errors = []
    next_url = request.args.get("next", "")

    if request.method == "POST":
        username_or_email = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_url = request.form.get("next", next_url)
        next_url = safe_next_url(next_url)

        if not username_or_email or not password:
            errors.append("Username/email and password are required.")
        else:
            db = get_db()
            user = db.execute(
                "SELECT * FROM users WHERE username = ? OR email = ?",
                (username_or_email, username_or_email)
            ).fetchone()

            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]

                flash("Logged in successfully.", "success")
                return redirect(next_url)

            errors.append("Invalid username/email or password.")

    return render_template("login.html", mode="login", errors=errors, next_url=next_url)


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
    api_key_row = db.execute(
        """
        SELECT key_prefix, label, created_at
        FROM api_keys
        WHERE user_id = ? AND revoked_at IS NULL
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],)
    ).fetchone()

    api_key = api_key_row["key_prefix"] if api_key_row else None
    return render_template("dashboard.html", api_key=api_key, username=session.get("username"))


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key_route():
    label = request.form.get("key_label", "").strip() or None
    api_key = generate_api_key(session["user_id"], label)

    flash("API key generated: " + api_key + " Store it safely; it will not be shown again.", "success")
    return redirect(url_for("dashboard"))


@app.route("/api/validate", methods=["GET", "POST"])
def validate_api_key():
    api_key = request.form.get("api_key") or request.args.get("api_key") or request.headers.get("X-API-Key")
    user = get_user_by_api_key(api_key)

    if user:
        conn = sqlite3.connect(DATABASE)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")

        try:
            conn.execute(
                "UPDATE api_keys SET last_used_at = datetime('now') WHERE api_key = ?",
                (api_key,)
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify(valid=True, user_id=user["id"], username=user["username"])

    return jsonify(valid=False), 401


init_db()

if __name__ == "__main__":
    app.run(debug=True)

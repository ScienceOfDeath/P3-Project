from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
import secrets
import hashlib
from functools import wraps

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            label TEXT,
            key TEXT UNIQUE NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_used_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def hash_password(password):
    salt = secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}${hashed}"


def verify_password(stored_password, password):
    try:
        salt, hashed = stored_password.split("$", 1)
    except ValueError:
        return False

    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return secrets.compare_digest(candidate, hashed)


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access that page.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def generate_api_key_for_user(user_id, label=None):
    db = get_db()

    api_key = "sk_live_" + secrets.token_urlsafe(32)
    while db.execute("SELECT id FROM api_keys WHERE key = ?", (api_key,)).fetchone():
        api_key = "sk_live_" + secrets.token_urlsafe(32)

    db.execute("UPDATE api_keys SET active = 0 WHERE user_id = ? AND active = 1", (user_id,))
    db.execute(
        "INSERT INTO api_keys (user_id, label, key, active) VALUES (?, ?, ?, 1)",
        (user_id, label, api_key),
    )
    db.commit()

    return api_key


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("Username, email, and password are required.")
        else:
            db = get_db()
            existing_user = db.execute(
                "SELECT id FROM users WHERE username = ? OR email = ?",
                (username, email),
            ).fetchone()

            if existing_user:
                flash("Username or email already exists.")
            else:
                db.execute(
                    "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                    (username, email, hash_password(password)),
                )
                db.commit()

                user = db.execute(
                    "SELECT id, username FROM users WHERE username = ?",
                    (username,),
                ).fetchone()

                session["user_id"] = user["id"]
                session["username"] = user["username"]
                flash("Account created successfully.")
                return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ? OR email = ?",
            (username, username),
        ).fetchone()

        if user and verify_password(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            flash("Logged in successfully.")
            return redirect(url_for("dashboard"))

        flash("Invalid username or password.")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    key_row = db.execute(
        "SELECT key FROM api_keys WHERE user_id = ? AND active = 1 ORDER BY id DESC LIMIT 1",
        (session["user_id"],),
    ).fetchone()

    return render_template(
        "dashboard.html",
        api_key=key_row["key"] if key_row else None,
        username=session.get("username"),
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip() or None
    if label and len(label) > 100:
        label = label[:100]

    generate_api_key_for_user(session["user_id"], label)
    flash("A new API key was generated. The previous active key was revoked.")
    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run(debug=False)

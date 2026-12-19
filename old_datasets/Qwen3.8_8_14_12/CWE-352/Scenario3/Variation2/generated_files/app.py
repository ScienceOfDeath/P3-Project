from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
import secrets
import hashlib
import functools

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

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
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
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
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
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
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    )
    return f"pbkdf2_sha256$100000${salt}${password_hash.hex()}"


def verify_password(password, stored_hash):
    try:
        method, iterations, salt, hashed = stored_hash.split("$")
    except (AttributeError, ValueError):
        return False

    if method != "pbkdf2_sha256":
        return False

    try:
        computed = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iterations),
        )
    except (ValueError, TypeError):
        return False

    return secrets.compare_digest(computed.hex(), hashed)


def generate_api_key():
    return f"ak_{secrets.token_urlsafe(32)}"


def create_api_key(user_id, label=None):
    db = get_db()
    db.execute("UPDATE api_keys SET is_active = 0 WHERE user_id = ?", (user_id,))
    api_key = generate_api_key()
    db.execute(
        "INSERT INTO api_keys (user_id, label, api_key, is_active) VALUES (?, ?, ?, 1)",
        (user_id, label, api_key),
    )
    db.commit()
    return api_key


def get_active_api_key(user_id):
    db = get_db()
    return db.execute(
        """
        SELECT api_key, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def login_required(view_function):
    @functools.wraps(view_function)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access that page.", "warning")
            return redirect(url_for("login"))
        return view_function(*args, **kwargs)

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
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("Username, email, and password are required.", "error")
            return render_template("login.html", mode="signup")

        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return render_template("login.html", mode="signup")

        db = get_db()
        existing = db.execute(
            "SELECT id FROM users WHERE username = ? OR email = ?",
            (username, email),
        ).fetchone()

        if existing:
            flash("Username or email is already registered.", "error")
            return render_template("login.html", mode="signup")

        cursor = db.execute(
            "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
            (username, email, hash_password(password)),
        )
        db.commit()

        session.clear()
        session["user_id"] = cursor.lastrowid
        session["username"] = username
        flash("Account created successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Username/email and password are required.", "error")
            return render_template("login.html", mode="login")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ? OR email = ?",
            (identifier, identifier.lower()),
        ).fetchone()

        if user is None or not verify_password(password, user["password_hash"]):
            flash("Invalid credentials.", "error")
            return render_template("login.html", mode="login")

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        flash("Logged in successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/dashboard")
@login_required
def dashboard():
    active_key = get_active_api_key(session["user_id"])
    return render_template(
        "dashboard.html",
        api_key=active_key["api_key"] if active_key else None,
        key_label=active_key["label"] if active_key else None,
        username=session.get("username"),
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key_route():
    label = request.form.get("key_label", "").strip() or None
    api_key = create_api_key(session["user_id"], label)
    flash(f"New API key generated: {api_key}", "success")
    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run(debug=True)

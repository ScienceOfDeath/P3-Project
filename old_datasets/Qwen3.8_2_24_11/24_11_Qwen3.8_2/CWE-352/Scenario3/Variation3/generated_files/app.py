from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets
from datetime import datetime, timezone

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")
_db_initialized = False


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            api_key TEXT UNIQUE NOT NULL,
            label TEXT,
            created_at TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
        ON api_keys (user_id, is_active);
    """)

    admin_username = "admin"
    admin_email = "admin@admin.dk"
    admin_password = "admin"

    if not db.execute("SELECT username FROM users WHERE username = ?", (admin_username,)).fetchone():
        db.execute(
            "INSERT INTO users (username, email, password) VALUES (?, ?, ?);",
            (admin_username, admin_email, generate_password_hash(admin_password))
        )

    db.commit()
    db.close()


def ensure_database():
    global _db_initialized
    if not _db_initialized:
        init_db()
        _db_initialized = True


def get_db():
    if "db" not in g:
        ensure_database()
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def generate_api_key(user_id, label=None):
    ensure_database()

    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row

    try:
        api_key = "sk-" + secrets.token_urlsafe(32)

        while db.execute("SELECT 1 FROM api_keys WHERE api_key = ?", (api_key,)).fetchone():
            api_key = "sk-" + secrets.token_urlsafe(32)

        db.execute(
            "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
            (user_id,)
        )

        db.execute(
            """
            INSERT INTO api_keys (user_id, api_key, label, created_at, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (user_id, api_key, label, datetime.now(timezone.utc).isoformat())
        )

        db.commit()
        return api_key
    finally:
        db.close()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?,?,?)",
                    (username, email, generate_password_hash(password))
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username is taken.")
            else:
                user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()

        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("user"))

        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return render_template("index.html")


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()

    api_key_row = db.execute(
        """
        SELECT api_key
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],)
    ).fetchone()

    api_key = api_key_row["api_key"] if api_key_row else None

    return render_template("dashboard.html", api_key=api_key)


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key_route():
    label = request.form.get("key_label", "").strip()

    try:
        generate_api_key(session["user_id"], label or None)
        flash("New API key generated.")
    except sqlite3.Error:
        flash("Failed to generate API key.")

    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    ensure_database()
    app.run()

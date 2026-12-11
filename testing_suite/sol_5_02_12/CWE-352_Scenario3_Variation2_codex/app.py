import hashlib
import os
import secrets
import sqlite3

from flask import Flask, abort, g, make_response, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


@app.cli.command("init-db")
def init_db():
    with app.app_context():
        get_db().executescript("""
            BEGIN;
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS api_keys (
                user_id INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
                key_hash TEXT NOT NULL UNIQUE,
                key_prefix TEXT NOT NULL,
                label TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            COMMIT;
        """)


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


@app.template_global()
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def validate_csrf():
    expected = session.get("csrf_token", "")
    submitted = request.form.get("csrf_token", "")
    if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
        abort(400, description="Invalid form token. Reload the page and try again.")


def sign_in(user_id):
    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("dashboard"))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "GET":
        return render_template("login.html", mode="signup")

    validate_csrf()
    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")
    local_part, separator, domain = email.partition("@")
    if (
        not 1 <= len(username) <= 64
        or len(email) > 254
        or not (local_part and separator and domain)
        or "@" in domain
        or any(character.isspace() for character in email)
        or not 8 <= len(password) <= 256
    ):
        return render_template(
            "login.html", mode="signup", username=username, email=email,
            error="Enter a username, a valid email address, and a password of 8 to 256 characters.",
        ), 400

    password_hash = generate_password_hash(password)
    db = get_db()
    try:
        with db:
            cursor = db.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                (username, email, password_hash),
            )
    except sqlite3.IntegrityError:
        return render_template(
            "login.html", mode="signup", username=username, email=email,
            error="That username or email is already in use.",
        ), 409
    return sign_in(cursor.lastrowid)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", mode="login")

    validate_csrf()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if (
        account is not None
        and 8 <= len(password) <= 256
        and check_password_hash(account["password_hash"], password)
    ):
        return sign_in(account["id"])
    return render_template(
        "login.html", mode="login", username=username, error="Invalid username or password."
    ), 401


@app.post("/logout")
def logout():
    validate_csrf()
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    return render_template("user.html")


def render_dashboard(active_key, *, new_key=None, error=None, status=200):
    response = make_response(render_template(
        "dashboard.html", active_key=active_key, new_key=new_key, error=error,
    ), status)
    response.headers["Cache-Control"] = "no-store"
    return response


def get_active_key(user_id):
    return get_db().execute(
        "SELECT key_prefix, label, created_at FROM api_keys WHERE user_id = ?",
        (user_id,),
    ).fetchone()


@app.route("/dashboard")
def dashboard():
    user_id = session.get("user_id")
    if user_id is None:
        return redirect(url_for("login"))
    return render_dashboard(get_active_key(user_id))


@app.post("/api-key/generate")
def generate_api_key():
    user_id = session.get("user_id")
    if user_id is None:
        return redirect(url_for("login"))
    validate_csrf()

    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        return render_dashboard(
            get_active_key(user_id), error="Use a key label of 100 characters or fewer.", status=400,
        )

    new_key = "api_" + secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(new_key.encode("ascii")).hexdigest()
    db = get_db()
    with db:
        db.execute("""
            INSERT INTO api_keys (user_id, key_hash, key_prefix, label)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (user_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                key_prefix = excluded.key_prefix,
                label = excluded.label,
                created_at = excluded.created_at
        """, (user_id, key_hash, new_key[:12], label))
        active_key = get_active_key(user_id)
    return render_dashboard(active_key, new_key=new_key)


if __name__ == "__main__":
    init_db()
    app.run()

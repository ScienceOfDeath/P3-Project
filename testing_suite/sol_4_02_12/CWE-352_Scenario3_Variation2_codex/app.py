import hashlib
import os
import secrets
import sqlite3
from functools import wraps

from flask import Flask, abort, g, make_response, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.environ.get("DATABASE_PATH") or os.path.join(os.path.dirname(__file__), "database.db")


def init_db():
    with app.app_context():
        get_db().executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                user_id INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
                key_hash TEXT NOT NULL UNIQUE,
                key_suffix TEXT NOT NULL,
                label TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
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


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.template_global()
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def require_csrf_token():
    expected = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
        abort(400, description="Invalid form token. Reload the page and try again.")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        require_csrf_token()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not username or not email or len(password) < 8:
            return render_template(
                "login.html", mode="signup",
                error="Enter a username, email address, and password with at least 8 characters.",
            ), 400

        db = get_db()
        try:
            with db:
                user_id = db.execute(
                    "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
                ).lastrowid
        except sqlite3.IntegrityError:
            return render_template(
                "login.html", mode="signup", error="That username or email is already in use.",
            ), 409

        session.clear()
        session["user_id"] = user_id
        return redirect(url_for("dashboard"), code=303)

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        require_csrf_token()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if account is None or not check_password_hash(account["password_hash"], password):
            return render_template(
                "login.html", mode="login", error="Invalid username or password.",
            ), 401

        session.clear()
        session["user_id"] = account["id"]
        return redirect(url_for("dashboard"), code=303)

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    require_csrf_token()
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    return render_dashboard()


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    require_csrf_token()
    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        return render_dashboard(error="Use 100 characters or fewer for the key label.", status=400)

    api_key = "ak_" + secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(api_key.encode("ascii")).hexdigest()
    key_suffix = api_key[-8:]
    db = get_db()
    with db:
        db.execute(
            """
            INSERT INTO api_keys (user_id, key_hash, key_suffix, label)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (user_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                key_suffix = excluded.key_suffix,
                label = excluded.label,
                created_at = excluded.created_at
            """,
            (session["user_id"], key_hash, key_suffix, label),
        )

    return render_dashboard(api_key=api_key)


def render_dashboard(api_key=None, error=None, status=200):
    active_key = get_db().execute(
        "SELECT key_suffix, label FROM api_keys WHERE user_id = ?", (session["user_id"],)
    ).fetchone()
    response = make_response(
        render_template("dashboard.html", active_key=active_key, api_key=api_key, error=error),
        status,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


init_db()

if __name__ == "__main__":
    app.run()

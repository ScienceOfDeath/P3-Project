import os
import secrets
import sqlite3
from functools import wraps
from hashlib import sha256
from pathlib import Path

from flask import (
    Flask,
    abort,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.update(
    DATABASE=os.environ.get("API_KEY_DATABASE", Path(app.instance_path) / "app.sqlite3"),
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=16 * 1024,
)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS api_keys (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            key_hash TEXT NOT NULL UNIQUE,
            key_prefix TEXT NOT NULL,
            label TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS app_settings (
            name TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
    """)
    app.secret_key = os.environ.get("SECRET_KEY")
    if not app.secret_key:
        with db:
            db.execute(
                "INSERT INTO app_settings (name, value) VALUES ('session_secret', ?) "
                "ON CONFLICT (name) DO NOTHING",
                (secrets.token_hex(32),),
            )
            app.secret_key = db.execute(
                "SELECT value FROM app_settings WHERE name = 'session_secret'"
            ).fetchone()["value"]


@app.template_global()
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.before_request
def check_csrf():
    if request.method == "POST" and request.url_rule is not None:
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, "Invalid form token. Reload the page and try again.")


@app.after_request
def prevent_sensitive_caching(response):
    if request.endpoint in {"signup", "login", "logout", "user", "dashboard", "generate_api_key"}:
        response.headers["Cache-Control"] = "no-store"
    return response


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"), code=303)
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "GET":
        return render_template("login.html", mode="signup")

    username = request.form.get("username", "").strip().casefold()
    password = request.form.get("password", "")
    if not 1 <= len(username) <= 64 or not 12 <= len(password) <= 256:
        return render_template(
            "login.html", mode="signup",
            error="Enter a username of 1 to 64 characters and a password of 12 to 256 characters.",
        ), 400

    db = get_db()
    with db:
        created = db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?) "
            "ON CONFLICT (username) DO NOTHING",
            (username, generate_password_hash(password)),
        )
    if created.rowcount == 0:
        return render_template(
            "login.html", mode="signup", error="That username is already in use.",
        ), 409

    session.clear()
    session["user_id"] = created.lastrowid
    return redirect(url_for("dashboard"), code=303)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", mode="login")

    username = request.form.get("username", "").strip().casefold()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if (
        account is None
        or len(password) > 256
        or not check_password_hash(account["password_hash"], password)
    ):
        return render_template(
            "login.html", mode="login", error="Invalid username or password.",
        ), 401

    session.clear()
    session["user_id"] = account["id"]
    return redirect(url_for("dashboard"), code=303)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


def active_key():
    return get_db().execute(
        "SELECT key_prefix, label, created_at FROM api_keys WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()


@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", active_key=active_key())


@app.post("/api-key/generate")
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        return render_template(
            "dashboard.html", active_key=active_key(),
            error="Enter a key label of 100 characters or fewer.",
        ), 400

    api_key = "ak_" + secrets.token_urlsafe(32)
    key_hash = sha256(api_key.encode("ascii")).hexdigest()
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
        """, (session["user_id"], key_hash, api_key[:12], label))
        key = active_key()
    return render_template("dashboard.html", active_key=key, api_key=api_key)


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run()

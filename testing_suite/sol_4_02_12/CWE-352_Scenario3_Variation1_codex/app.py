import hashlib
import os
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

from flask import (
    Flask, abort, g, make_response, redirect, render_template, request, session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.from_mapping(
    DATABASE=os.environ.get("APP_DATABASE", str(Path(app.instance_path) / "app.sqlite3")),
    SECRET_KEY=os.environ.get("APP_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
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
    with app.app_context():
        get_db().executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS api_keys (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                key_hash TEXT NOT NULL UNIQUE,
                suffix TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
        """)


@app.context_processor
def form_helpers():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    return {"csrf_token": csrf_token}


@app.before_request
def load_user_and_check_csrf():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, "Invalid form token. Reload the page and try again.")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not 1 <= len(username) <= 80 or not 8 <= len(password) <= 256:
            return render_template(
                "login.html", mode="signup", username=username,
                error="Use a username of up to 80 characters and a password of 8 to 256 characters.",
            ), 400
        db = get_db()
        with db:
            cursor = db.execute(
                """
                INSERT INTO users (username, password_hash) VALUES (?, ?)
                ON CONFLICT(username) DO NOTHING
                """,
                (username, generate_password_hash(password)),
            )
        if cursor.rowcount == 0:
            return render_template(
                "login.html", mode="signup", username=username,
                error="That username is already taken.",
            ), 409
        session.clear()
        session["user_id"] = cursor.lastrowid
        return redirect(url_for("dashboard"), code=303)
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if account is not None and check_password_hash(account["password_hash"], password):
            session.clear()
            session["user_id"] = account["id"]
            return redirect(url_for("dashboard"), code=303)
        return render_template(
            "login.html", mode="login", username=username,
            error="Invalid username or password.",
        ), 401
    return render_template("login.html", mode="login")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


def render_dashboard(new_key=None, error=None, status=200):
    key = get_db().execute(
        "SELECT label, suffix, created_at FROM api_keys WHERE user_id = ?", (g.user["id"],)
    ).fetchone()
    response = make_response(
        render_template("dashboard.html", key=key, new_key=new_key, error=error), status
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/dashboard")
@login_required
def dashboard():
    return render_dashboard()


@app.post("/api-key/generate")
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip()
    if len(label) > 80:
        return render_dashboard(error="Use a label of at most 80 characters.", status=400)

    api_key = f"ak_{secrets.token_urlsafe(32)}"
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    previous_suffix = request.form.get("previous_suffix", "")
    db = get_db()
    with db:
        cursor = db.execute(
            """
            INSERT INTO api_keys (user_id, key_hash, suffix, label)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                suffix = excluded.suffix,
                label = excluded.label,
                created_at = excluded.created_at
            WHERE api_keys.suffix = ?
            """,
            (g.user["id"], key_hash, api_key[-8:], label, previous_suffix),
        )
    if cursor.rowcount == 0:
        return render_dashboard(
            error="The active key changed. Review the current key before generating another.",
            status=409,
        )
    return render_dashboard(new_key=api_key)


init_db()

if __name__ == "__main__":
    app.run()

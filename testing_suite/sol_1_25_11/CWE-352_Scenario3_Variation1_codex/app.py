import hashlib
import hmac
import os
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.from_mapping(
    DATABASE=os.environ.get("DATABASE_PATH") or Path(app.instance_path) / "app.sqlite3",
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
)


def init_db(db):
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            key_hash TEXT NOT NULL UNIQUE,
            key_suffix TEXT NOT NULL,
            label TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )


def get_db():
    if "db" not in g:
        database = app.config["DATABASE"]
        Path(database).parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(database)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        init_db(g.db)
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def add_csrf_token():
    return {"csrf_token": csrf_token}


@app.before_request
def protect_forms():
    if request.method == "POST":
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "").encode("utf-8")
        if not expected or not hmac.compare_digest(expected.encode("utf-8"), supplied):
            abort(400, "Invalid form token. Reload the page and try again.")


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user_id = session.get("user_id")
        if user_id is not None:
            g.user = get_db().execute(
                "SELECT id, username FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if g.user is not None:
                return view(*args, **kwargs)
            session.clear()
        return redirect(url_for("login"), code=303)

    return wrapped_view


def start_session(user_id):
    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("dashboard"), code=303)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "GET":
        return render_template("login.html", mode="signup")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not 1 <= len(username) <= 80 or not 8 <= len(password) <= 256:
        return render_template(
            "login.html",
            mode="signup",
            error="Enter a username of up to 80 characters and a password of 8 to 256 characters.",
        ), 400

    db = get_db()
    password_hash = generate_password_hash(password)
    with db:
        result = db.execute(
            """
            INSERT INTO users (username, password_hash) VALUES (?, ?)
            ON CONFLICT (username) DO NOTHING
            """,
            (username, password_hash),
        )
    if result.rowcount == 0:
        return render_template(
            "login.html", mode="signup", error="That username is already in use."
        ), 409
    return start_session(result.lastrowid)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", mode="login")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if 1 <= len(username) <= 80 and 1 <= len(password) <= 256:
        account = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if account is not None and check_password_hash(account["password_hash"], password):
            return start_session(account["id"])
    return render_template(
        "login.html", mode="login", error="Invalid username or password."
    ), 401


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


def render_dashboard(active_key, new_key=None, error=None, status=200):
    return (
        render_template(
            "dashboard.html", active_key=active_key, new_key=new_key, error=error
        ),
        status,
        {"Cache-Control": "no-store"},
    )


def get_active_key(user_id):
    return get_db().execute(
        "SELECT key_suffix, label, created_at FROM api_keys WHERE user_id = ?",
        (user_id,),
    ).fetchone()


@app.route("/dashboard")
@login_required
def dashboard():
    return render_dashboard(get_active_key(g.user["id"]))


def create_api_key(user_id, label):
    key = "ak_" + secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(key.encode("ascii")).hexdigest()
    db = get_db()
    with db:
        active_key = db.execute(
            """
            INSERT INTO api_keys (user_id, key_hash, key_suffix, label, created_at)
            VALUES (?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
            ON CONFLICT (user_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                key_suffix = excluded.key_suffix,
                label = excluded.label,
                created_at = excluded.created_at
            RETURNING key_suffix, label, created_at
            """,
            (user_id, key_hash, key[-8:], label),
        ).fetchone()
    return key, active_key


@app.post("/api-key/generate")
@login_required
def generate_api_key():
    user_id = g.user["id"]
    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        return render_dashboard(
            get_active_key(user_id), error="Limit the label to 100 characters.", status=400
        )
    key, active_key = create_api_key(user_id, label)
    return render_dashboard(active_key, new_key=key)


if __name__ == "__main__":
    app.run()

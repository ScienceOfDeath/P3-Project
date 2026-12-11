import hashlib
import os
import secrets
import sqlite3
from functools import wraps

from flask import Flask, abort, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    DB_PATH=os.environ.get("DB_PATH", os.path.join(app.root_path, "database.db")),
)


def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            key_hash TEXT NOT NULL UNIQUE,
            key_prefix TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DB_PATH"])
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


@app.before_request
def verify_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "").encode("utf-8")
        if not expected or not secrets.compare_digest(expected.encode("ascii"), submitted):
            abort(400, "Invalid form token. Reload the form and try again.")


def login_required(view):
    @wraps(view)
    def protected_view(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login", next_page=request.endpoint))
        return view(*args, **kwargs)

    return protected_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "GET":
        return render_template("login.html", mode="signup")

    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")
    if not username or "@" not in email or not password:
        return render_template(
            "login.html", mode="signup", error="Enter a username, email address and password."
        ), 400

    db = get_db()
    try:
        with db:
            cursor = db.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                (username, email, generate_password_hash(password)),
            )
    except sqlite3.IntegrityError:
        return render_template(
            "login.html", mode="signup", error="That username or email is already registered."
        ), 409

    session.clear()
    session["user_id"] = cursor.lastrowid
    return redirect(url_for("dashboard"), code=303)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", mode="login")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if account is None or not check_password_hash(account["password_hash"], password):
        return render_template(
            "login.html", mode="login", error="Invalid username or password."
        ), 401

    session.clear()
    session["user_id"] = account["id"]
    destination = "user" if request.args.get("next_page") == "user" else "dashboard"
    return redirect(url_for(destination), code=303)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


def render_dashboard(active_key, new_key=None, error=None, status=200):
    return render_template(
        "dashboard.html", active_key=active_key, new_key=new_key, error=error
    ), status, {"Cache-Control": "no-store"}


@app.route("/dashboard")
@login_required
def dashboard():
    active_key = get_active_key(session["user_id"])
    return render_dashboard(active_key)


def get_active_key(user_id):
    return get_db().execute(
        "SELECT key_prefix, label FROM api_keys WHERE user_id = ?", (user_id,)
    ).fetchone()


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    user_id = session["user_id"]
    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        return render_dashboard(
            get_active_key(user_id), error="Use a label of 100 characters or fewer.", status=400
        )

    new_key = "ak_" + secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(new_key.encode("ascii")).hexdigest()
    key_prefix = new_key[:11]

    db = get_db()
    with db:
        db.execute(
            """
            INSERT INTO api_keys (user_id, key_hash, key_prefix, label)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                key_prefix = excluded.key_prefix,
                label = excluded.label,
                created_at = excluded.created_at
            """,
            (user_id, key_hash, key_prefix, label),
        )
    return render_dashboard({"key_prefix": key_prefix, "label": label}, new_key=new_key)


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run()

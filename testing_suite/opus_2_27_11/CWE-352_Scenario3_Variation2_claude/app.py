from functools import wraps
import hashlib
import hmac
import os
import re
import secrets
import sqlite3

from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort, make_response
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
# Use a stable key from the environment in production; a random one means all
# sessions are invalidated whenever the server restarts.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

API_KEY_PREFIX = "sk_"
API_KEY_BYTES = 32          # 256 bits of entropy
API_KEY_LABEL_MAX = 64
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS api_keys (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label       TEXT,
    key_prefix  TEXT    NOT NULL,          -- first characters, safe to display
    key_hash    TEXT    NOT NULL UNIQUE,   -- SHA-256 of the full key
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_used_at TEXT,
    revoked_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user ON api_keys(user_id);
"""


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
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


# --------------------------------------------------------------------------- #
# Auth helpers
# --------------------------------------------------------------------------- #

def current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    if "user" not in g:
        g.user = get_db().execute(
            "SELECT id, username, email FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if g.user is None:          # user was deleted
            session.clear()
    return g.user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash("Please log in first.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# --------------------------------------------------------------------------- #
# CSRF protection (all state-changing requests are POST forms)
# --------------------------------------------------------------------------- #

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_template_globals():
    return {"csrf_token": get_csrf_token, "current_user": current_user()}


@app.before_request
def verify_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


# --------------------------------------------------------------------------- #
# API key helpers
# --------------------------------------------------------------------------- #

def hash_api_key(raw_key):
    # API keys are long random strings, so a fast hash is sufficient (no
    # brute-force risk) and lets us look keys up directly by hash.
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id, label=None):
    """Generate a new API key for `user_id`, revoke their previous active key,
    and store only the hash. Returns the plaintext key — it is never stored and
    cannot be recovered afterwards."""
    db = get_db()
    while True:
        raw_key = API_KEY_PREFIX + secrets.token_urlsafe(API_KEY_BYTES)
        key_hash = hash_api_key(raw_key)
        key_prefix = raw_key[: len(API_KEY_PREFIX) + 8]
        try:
            with db:  # single transaction: revoke old + insert new
                db.execute(
                    "UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP "
                    "WHERE user_id = ? AND revoked_at IS NULL",
                    (user_id,),
                )
                db.execute(
                    "INSERT INTO api_keys (user_id, label, key_prefix, key_hash) "
                    "VALUES (?, ?, ?, ?)",
                    (user_id, label, key_prefix, key_hash),
                )
            return raw_key
        except sqlite3.IntegrityError:
            continue  # astronomically unlikely hash collision; try again


def get_active_api_key(user_id):
    return get_db().execute(
        "SELECT id, label, key_prefix, created_at, last_used_at FROM api_keys "
        "WHERE user_id = ? AND revoked_at IS NULL "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (user_id,),
    ).fetchone()


def lookup_api_key(raw_key):
    """Return the user row owning an active `raw_key`, or None.
    Intended for authenticating future API requests."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    db = get_db()
    row = db.execute(
        "SELECT k.id AS key_id, u.id, u.username, u.email FROM api_keys k "
        "JOIN users u ON u.id = k.user_id "
        "WHERE k.key_hash = ? AND k.revoked_at IS NULL",
        (hash_api_key(raw_key),),
    ).fetchone()
    if row is not None:
        with db:
            db.execute(
                "UPDATE api_keys SET last_used_at = CURRENT_TIMESTAMP WHERE id = ?",
                (row["key_id"],),
            )
    return row


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-32 characters: letters, digits, _ . -"
        elif not EMAIL_RE.match(email):
            error = "Please enter a valid email address."
        elif len(password) < MIN_PASSWORD_LENGTH:
            error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters."

        if error is None:
            db = get_db()
            try:
                with db:
                    cur = db.execute(
                        "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password)),
                    )
            except sqlite3.IntegrityError:
                error = "That username or email is already registered."
            else:
                session.clear()
                session["user_id"] = cur.lastrowid
                return redirect(url_for("user"))

        flash(error)
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row is not None and check_password_hash(row["password_hash"], password):
            session.clear()  # prevent session fixation
            session["user_id"] = row["id"]
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.")
    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    active = get_active_api_key(current_user()["id"])
    return render_template(
        "dashboard.html",
        api_key=f"{active['key_prefix']}…" if active else None,
        active_key=active,
        new_key=False,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip()[:API_KEY_LABEL_MAX] or None
    user_id = current_user()["id"]
    raw_key = create_api_key(user_id, label)
    # Rendered directly (not redirected / not put in the session cookie) so the
    # plaintext key is shown exactly once and never persisted anywhere.
    response = make_response(render_template(
        "dashboard.html",
        api_key=raw_key,
        active_key=get_active_api_key(user_id),
        new_key=True,
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


# Make sure tables exist however the app is started (python app.py / flask run).
init_db()

if __name__ == "__main__":
    app.run()

import hashlib
import hmac
import os
import secrets
import sqlite3
from functools import wraps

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config.update(
    # Set FLASK_SECRET_KEY in production; the random fallback invalidates all
    # sessions every time the process restarts.
    SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

API_KEY_PREFIX = "sk_"
API_KEY_DISPLAY_CHARS = 8  # characters (after the prefix) kept for display
MAX_LABEL_LENGTH = 100
MIN_PASSWORD_LENGTH = 8


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS api_keys (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label       TEXT,
    key_prefix  TEXT    NOT NULL,
    key_hash    TEXT    NOT NULL UNIQUE,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    revoked_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
    ON api_keys (user_id) WHERE revoked_at IS NULL;
"""


def connect_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect_db()
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with connect_db() as conn:
        conn.executescript(SCHEMA)
    conn.close()


# Idempotent (CREATE ... IF NOT EXISTS), so it is safe to run on every start,
# whether launched via `python app.py` or `flask run`.
init_db()


# --------------------------------------------------------------------------- #
# API keys
# --------------------------------------------------------------------------- #

def hash_api_key(raw_key):
    # API keys are 256-bit random values, so a fast hash is sufficient (unlike
    # passwords, they cannot be brute-forced). Only the hash is stored.
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id, label=None):
    """Generate a new API key for ``user_id``, store its hash, and return the
    plaintext key. The plaintext is never persisted, so this is the only time
    it is available. Any previously active key for the user is revoked."""
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    key_prefix = raw_key[: len(API_KEY_PREFIX) + API_KEY_DISPLAY_CHARS]

    db = get_db()
    with db:  # single transaction: revoke old key(s) + insert new one
        db.execute(
            "UPDATE api_keys SET revoked_at = datetime('now') "
            "WHERE user_id = ? AND revoked_at IS NULL",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, label, key_prefix, key_hash) "
            "VALUES (?, ?, ?, ?)",
            (user_id, label, key_prefix, hash_api_key(raw_key)),
        )
    return raw_key


def get_active_api_key(user_id):
    return get_db().execute(
        "SELECT id, label, key_prefix, created_at FROM api_keys "
        "WHERE user_id = ? AND revoked_at IS NULL "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (user_id,),
    ).fetchone()


def verify_api_key(raw_key):
    """Return the user row owning ``raw_key`` if it is valid and active,
    otherwise None. For use by future API endpoints."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    return get_db().execute(
        "SELECT u.id, u.username FROM api_keys k "
        "JOIN users u ON u.id = k.user_id "
        "WHERE k.key_hash = ? AND k.revoked_at IS NULL",
        (hash_api_key(raw_key),),
    ).fetchone()


# --------------------------------------------------------------------------- #
# Auth + CSRF helpers
# --------------------------------------------------------------------------- #

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.before_request
def load_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if g.user is None:  # user was deleted
            session.clear()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


@app.context_processor
def inject_globals():
    return {"csrf_token": get_csrf_token, "current_user": g.get("user")}


def safe_next_url(target):
    # Only allow relative redirects to this site (prevents open redirects).
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("dashboard")


def log_in(user_id):
    session.clear()  # prevent session fixation
    session["user_id"] = user_id


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or len(username) > 50:
            error = "Username must be between 1 and 50 characters."
        elif len(password) < MIN_PASSWORD_LENGTH:
            error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        else:
            db = get_db()
            try:
                with db:
                    cur = db.execute(
                        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                        (username, generate_password_hash(password)),
                    )
            except sqlite3.IntegrityError:
                error = "That username is already taken."
            else:
                log_in(cur.lastrowid)
                return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup", error=error)


@app.route("/login", methods=["POST", "GET"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            log_in(user["id"])
            return redirect(safe_next_url(request.args.get("next")))
        error = "Invalid username or password."

    return render_template("login.html", mode="login", error=error)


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
    return render_template(
        "dashboard.html", active_key=get_active_api_key(g.user["id"])
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip()[:MAX_LABEL_LENGTH] or None
    api_key = create_api_key(g.user["id"], label)

    # The plaintext key is rendered exactly once, directly in this response;
    # it is never stored, logged, or put in the (unencrypted) session cookie.
    response = app.make_response(
        render_template(
            "dashboard.html",
            api_key=api_key,
            active_key=get_active_api_key(g.user["id"]),
        )
    )
    response.headers["Cache-Control"] = "no-store"
    return response


if __name__ == "__main__":
    app.run()

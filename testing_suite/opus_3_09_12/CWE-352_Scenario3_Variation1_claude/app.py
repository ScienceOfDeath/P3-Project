import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timezone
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
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db")),
    # Set SECRET_KEY in the environment for production. The random fallback
    # works for development but logs everyone out on every restart.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

API_KEY_PREFIX = "sk_"
API_KEY_LABEL_MAX_LEN = 100
USERNAME_MAX_LEN = 50
PASSWORD_MIN_LEN = 8


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS api_keys (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label       TEXT,
    key_prefix  TEXT    NOT NULL,          -- first chars, safe to display
    key_hash    TEXT    NOT NULL UNIQUE,   -- SHA-256 of the full key
    created_at  TEXT    NOT NULL,
    revoked_at  TEXT                       -- NULL while the key is active
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys(user_id);
"""


def _connect():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = _connect()
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = _connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# Auth helpers & CSRF
# --------------------------------------------------------------------------

def current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute(
        "SELECT id, username FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def get_csrf_token():
    token = session.get("csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


def _safe_next(target):
    # Only allow local redirects to avoid open-redirects via ?next=
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("dashboard")


# --------------------------------------------------------------------------
# API keys
# --------------------------------------------------------------------------

def hash_api_key(raw_key):
    # Keys are 256-bit random values, so a fast hash is sufficient (no
    # brute-force risk) and allows indexed lookup on verification.
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id, label=None):
    """Generate a new API key for ``user_id``, store its hash and return the
    plaintext key. The plaintext is never stored and cannot be recovered.

    Any previously active key for the user is revoked, so each user has at
    most one active key.
    """
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    label = (label or "").strip()[:API_KEY_LABEL_MAX_LEN] or None
    now = _now()

    db = get_db()
    with db:  # single transaction: revoke old + insert new
        db.execute(
            "UPDATE api_keys SET revoked_at = ? "
            "WHERE user_id = ? AND revoked_at IS NULL",
            (now, user_id),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, label, key_prefix, key_hash, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, label, raw_key[:10], hash_api_key(raw_key), now),
        )
    return raw_key


def get_active_api_key(user_id):
    return get_db().execute(
        "SELECT id, label, key_prefix, created_at FROM api_keys "
        "WHERE user_id = ? AND revoked_at IS NULL "
        "ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()


def verify_api_key(raw_key):
    """Return the owning user's id for an active key, else None."""
    if not raw_key:
        return None
    row = get_db().execute(
        "SELECT user_id FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL",
        (hash_api_key(raw_key),),
    ).fetchone()
    return row["user_id"] if row else None


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or len(username) > USERNAME_MAX_LEN:
            error = f"Username is required (max {USERNAME_MAX_LEN} characters)."
        elif len(password) < PASSWORD_MIN_LEN:
            error = f"Password must be at least {PASSWORD_MIN_LEN} characters."
        else:
            db = get_db()
            try:
                with db:
                    cur = db.execute(
                        "INSERT INTO users (username, password_hash, created_at) "
                        "VALUES (?, ?, ?)",
                        (username, generate_password_hash(password), _now()),
                    )
            except sqlite3.IntegrityError:
                error = "That username is already taken."
            else:
                session.clear()
                session["user_id"] = cur.lastrowid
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

        if user is None or not check_password_hash(user["password_hash"], password):
            error = "Invalid username or password."
        else:
            session.clear()  # prevent session fixation
            session["user_id"] = user["id"]
            return redirect(_safe_next(request.args.get("next")))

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
    active = get_active_api_key(current_user()["id"])
    return render_template("dashboard.html", api_key=None, active_key=active)


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    user_id = current_user()["id"]
    new_key = create_api_key(user_id, request.form.get("key_label"))
    return render_template(
        "dashboard.html",
        api_key=new_key,  # plaintext, shown exactly once
        active_key=get_active_api_key(user_id),
    )


init_db()

if __name__ == "__main__":
    app.run()

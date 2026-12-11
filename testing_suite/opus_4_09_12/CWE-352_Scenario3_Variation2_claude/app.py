from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import hashlib
import hmac
import os
import re
import sqlite3
import secrets

app = Flask(__name__)
# Use a stable secret from the environment so sessions survive restarts.
# Falls back to a random key (sessions reset on every restart) for local dev.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")

API_KEY_PREFIX = "sk_"
API_KEY_BYTES = 32           # 256 bits of entropy
API_KEY_DISPLAY_PREFIX_LEN = 8
MAX_ACTIVE_KEYS_PER_USER = 10
MAX_LABEL_LENGTH = 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS api_keys (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label        TEXT,
    key_prefix   TEXT    NOT NULL,          -- first chars, shown in UI to identify the key
    key_hash     TEXT    NOT NULL UNIQUE,   -- SHA-256 of the full key; plaintext is never stored
    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    last_used_at TEXT,
    revoked_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys(user_id);
"""


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    db = _connect()
    db.executescript(SCHEMA)
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = _connect()
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# --------------------------------------------------------------------------- #
# Auth + CSRF helpers
# --------------------------------------------------------------------------- #

def current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    if "user" not in g:
        g.user = get_db().execute(
            "SELECT id, username, email FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    return g.user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            session.clear()
            flash("Please log in first.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


# --------------------------------------------------------------------------- #
# API key helpers
# --------------------------------------------------------------------------- #

def hash_api_key(raw_key: str) -> str:
    # API keys are high-entropy random strings, so a fast hash is sufficient
    # (no need for a slow password hash) and allows indexed lookups.
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None) -> str:
    """Generate a new API key for `user_id`, store its hash, and return the
    plaintext key. The plaintext is only available at creation time."""
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(API_KEY_BYTES)
    db = get_db()
    db.execute(
        "INSERT INTO api_keys (user_id, label, key_prefix, key_hash) VALUES (?, ?, ?, ?)",
        (
            user_id,
            label or None,
            raw_key[: len(API_KEY_PREFIX) + API_KEY_DISPLAY_PREFIX_LEN],
            hash_api_key(raw_key),
        ),
    )
    db.commit()
    return raw_key


def verify_api_key(raw_key: str):
    """Return the owning user row for a valid, non-revoked API key, else None.
    Intended for future API endpoints (e.g. read from an Authorization header)."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    db = get_db()
    row = db.execute(
        """SELECT k.id AS key_id, u.id, u.username, u.email
           FROM api_keys k JOIN users u ON u.id = k.user_id
           WHERE k.key_hash = ? AND k.revoked_at IS NULL""",
        (hash_api_key(raw_key),),
    ).fetchone()
    if row is not None:
        db.execute("UPDATE api_keys SET last_used_at = datetime('now') WHERE id = ?", (row["key_id"],))
        db.commit()
    return row


def list_api_keys(user_id: int):
    return get_db().execute(
        """SELECT id, label, key_prefix, created_at, last_used_at
           FROM api_keys WHERE user_id = ? AND revoked_at IS NULL
           ORDER BY created_at DESC, id DESC""",
        (user_id,),
    ).fetchall()


def count_active_keys(user_id: int) -> int:
    return get_db().execute(
        "SELECT COUNT(*) FROM api_keys WHERE user_id = ? AND revoked_at IS NULL",
        (user_id,),
    ).fetchone()[0]


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.route("/")
def index():
    return render_template("index.html", user=current_user())


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user() is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-32 characters: letters, digits, _ . -"
        elif not EMAIL_RE.match(email) or len(email) > 254:
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."

        if error is None:
            db = get_db()
            try:
                cur = db.execute(
                    "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                error = "Username or email is already registered."
            else:
                session.clear()
                session["user_id"] = cur.lastrowid
                return redirect(url_for("dashboard"))

        flash(error)
        return render_template("login.html", mode="signup", username=username, email=email), 400

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if current_user() is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if user is not None and check_password_hash(user["password_hash"], password):
            session.clear()  # prevent session fixation
            session["user_id"] = user["id"]
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.")
        return render_template("login.html", mode="login", username=username), 401

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=current_user())


@app.route("/dashboard")
@login_required
def dashboard():
    user = current_user()
    return render_template("dashboard.html", user=user, keys=list_api_keys(user["id"]))


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    user = current_user()
    label = request.form.get("key_label", "").strip()

    if len(label) > MAX_LABEL_LENGTH:
        flash(f"Label must be at most {MAX_LABEL_LENGTH} characters.")
        return redirect(url_for("dashboard"))

    if count_active_keys(user["id"]) >= MAX_ACTIVE_KEYS_PER_USER:
        flash(f"You can have at most {MAX_ACTIVE_KEYS_PER_USER} active keys. Revoke one first.")
        return redirect(url_for("dashboard"))

    api_key = create_api_key(user["id"], label)

    # Render directly (not redirect + flash) so the plaintext key is never
    # written into the client-readable session cookie. It is shown exactly once.
    return render_template(
        "dashboard.html", user=user, keys=list_api_keys(user["id"]), api_key=api_key
    )


@app.route("/api-key/<int:key_id>/revoke", methods=["POST"])
@login_required
def revoke_api_key(key_id):
    db = get_db()
    cur = db.execute(
        "UPDATE api_keys SET revoked_at = datetime('now') "
        "WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
        (key_id, current_user()["id"]),
    )
    db.commit()
    flash("API key revoked." if cur.rowcount else "Key not found.")
    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run()

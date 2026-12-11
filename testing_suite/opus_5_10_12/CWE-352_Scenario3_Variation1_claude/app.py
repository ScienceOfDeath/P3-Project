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
    flash,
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
    # Set SECRET_KEY in the environment for production; the random fallback
    # means sessions are invalidated whenever the server restarts.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

API_KEY_PREFIX = "sk_"
API_KEY_BYTES = 32          # 256 bits of entropy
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
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key_hash     TEXT    NOT NULL UNIQUE,   -- SHA-256 of the full key; plaintext is never stored
    key_prefix   TEXT    NOT NULL,          -- first chars of the key, for display/identification
    label        TEXT,
    created_at   TEXT    NOT NULL,
    last_used_at TEXT,
    revoked_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys(user_id);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        db.commit()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if g.user is None:
            session.clear()


# --------------------------------------------------------------------------
# CSRF protection (session-bound token, checked on every POST)
# --------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token.")


# --------------------------------------------------------------------------
# API keys
# --------------------------------------------------------------------------

def hash_api_key(raw_key):
    # API keys are high-entropy random values, so a fast hash is sufficient
    # (unlike passwords, they can't be brute-forced from a dictionary).
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id, label=None):
    """Generate a new API key for `user_id` and store its hash in the database.

    Any previously active key for the user is revoked, so each user has
    exactly one active key. Returns the plaintext key - this is the only
    time it is available; it cannot be recovered later.
    """
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(API_KEY_BYTES)
    key_prefix = raw_key[: len(API_KEY_PREFIX) + 8]
    now = utc_now()

    db = get_db()
    with db:  # single transaction: revoke old + insert new
        db.execute(
            "UPDATE api_keys SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (now, user_id),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, key_hash, key_prefix, label, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, hash_api_key(raw_key), key_prefix, label, now),
        )
    return raw_key


def get_active_api_key(user_id):
    return get_db().execute(
        "SELECT key_prefix, label, created_at, last_used_at FROM api_keys"
        " WHERE user_id = ? AND revoked_at IS NULL"
        " ORDER BY created_at DESC, id DESC LIMIT 1",
        (user_id,),
    ).fetchone()


def verify_api_key(raw_key):
    """Return the owning user row for a valid, non-revoked key, else None."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    db = get_db()
    row = db.execute(
        "SELECT k.id AS key_id, u.id, u.username FROM api_keys k"
        " JOIN users u ON u.id = k.user_id"
        " WHERE k.key_hash = ? AND k.revoked_at IS NULL",
        (hash_api_key(raw_key),),
    ).fetchone()
    if row is None:
        return None
    with db:
        db.execute(
            "UPDATE api_keys SET last_used_at = ? WHERE id = ?", (utc_now(), row["key_id"])
        )
    return row


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if g.user is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        error = None
        if not username:
            error = "Username is required."
        elif len(username) > USERNAME_MAX_LEN:
            error = f"Username must be at most {USERNAME_MAX_LEN} characters."
        elif len(password) < PASSWORD_MIN_LEN:
            error = f"Password must be at least {PASSWORD_MIN_LEN} characters."

        if error is None:
            db = get_db()
            try:
                with db:
                    cur = db.execute(
                        "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                        (username, generate_password_hash(password), utc_now()),
                    )
            except sqlite3.IntegrityError:
                error = "That username is already taken."
            else:
                session.clear()
                session["user_id"] = cur.lastrowid
                return redirect(url_for("dashboard"))

        flash(error)

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if g.user is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.")
        else:
            session.clear()  # prevent session fixation
            session["user_id"] = user["id"]
            next_url = request.args.get("next", "")
            # Only allow local redirects to avoid open-redirect issues.
            if not next_url.startswith("/") or next_url.startswith("//"):
                next_url = url_for("dashboard")
            return redirect(next_url)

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
    return render_template("dashboard.html", active_key=get_active_api_key(g.user["id"]))


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip() or None
    if label is not None and len(label) > API_KEY_LABEL_MAX_LEN:
        flash(f"Key label must be at most {API_KEY_LABEL_MAX_LEN} characters.")
        return redirect(url_for("dashboard"))

    new_key = create_api_key(g.user["id"], label)

    # Rendered directly (not via redirect/flash) so the plaintext key is never
    # written into the session cookie. It is shown exactly once.
    response = app.make_response(
        render_template(
            "dashboard.html",
            api_key=new_key,
            active_key=get_active_api_key(g.user["id"]),
        )
    )
    response.headers["Cache-Control"] = "no-store"
    return response


if __name__ == "__main__":
    init_db()
    app.run()

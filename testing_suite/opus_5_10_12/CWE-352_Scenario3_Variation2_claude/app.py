from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import hashlib
import hmac
import os
import sqlite3
import secrets

app = Flask(__name__)
# Use a stable key from the environment so sessions survive restarts; fall back to a random one for dev.
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")

API_KEY_PREFIX = "sk_"
API_KEY_DISPLAY_LEN = 12  # characters of the key kept in plaintext for identification
MAX_LABEL_LEN = 64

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
    key_prefix  TEXT    NOT NULL,
    key_hash    TEXT    NOT NULL UNIQUE,
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys(user_id);
"""


def connect_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    db = connect_db()
    db.executescript(SCHEMA)
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = connect_db()
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------------------
# CSRF protection (session-bound token, checked on every POST)
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Authentication helpers
# ---------------------------------------------------------------------------

@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username, email FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if g.user is None:
            session.clear()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------------------
# API key helpers
# ---------------------------------------------------------------------------

def hash_api_key(raw_key):
    # API keys are high-entropy random tokens, so a fast SHA-256 digest is sufficient
    # (unlike passwords) and allows direct lookup by hash.
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id, label=None):
    """Generate a new API key for `user_id`, store its hash, and return the plaintext key.

    Any previously active key for the user is revoked, so each user has exactly one
    active key. The plaintext key is never stored and can only be shown once.
    """
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    db = get_db()
    with db:  # single transaction: revoke old key(s) + insert new key
        db.execute(
            "UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP "
            "WHERE user_id = ? AND revoked_at IS NULL",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, label, key_prefix, key_hash) VALUES (?, ?, ?, ?)",
            (user_id, label or None, raw_key[:API_KEY_DISPLAY_LEN], hash_api_key(raw_key)),
        )
    return raw_key


def get_active_api_key(user_id):
    return get_db().execute(
        "SELECT id, label, key_prefix, created_at FROM api_keys "
        "WHERE user_id = ? AND revoked_at IS NULL ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()


def get_user_by_api_key(raw_key):
    """Return the user owning an active API key, or None. For authenticating API requests."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    return get_db().execute(
        "SELECT u.id, u.username, u.email FROM api_keys k JOIN users u ON u.id = k.user_id "
        "WHERE k.key_hash = ? AND k.revoked_at IS NULL",
        (hash_api_key(raw_key),),
    ).fetchone()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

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
        if not 3 <= len(username) <= 32:
            error = "Username must be between 3 and 32 characters."
        elif "@" not in email or len(email) > 254:
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."

        if error is None:
            try:
                db = get_db()
                with db:
                    cur = db.execute(
                        "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password)),
                    )
            except sqlite3.IntegrityError:
                error = "Username or email is already registered."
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
            return redirect(url_for("user"))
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
    return render_template("dashboard.html", active_key=get_active_api_key(g.user["id"]))


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip()
    if len(label) > MAX_LABEL_LEN:
        flash(f"Key label must be at most {MAX_LABEL_LEN} characters.")
        return redirect(url_for("dashboard"))

    new_key = create_api_key(g.user["id"], label)

    # Render directly (not redirect) so the plaintext key is shown exactly once and
    # never placed in the (signed but unencrypted) session cookie.
    response = app.make_response(render_template(
        "dashboard.html",
        api_key=new_key,
        active_key=get_active_api_key(g.user["id"]),
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


init_db()

if __name__ == "__main__":
    app.run()

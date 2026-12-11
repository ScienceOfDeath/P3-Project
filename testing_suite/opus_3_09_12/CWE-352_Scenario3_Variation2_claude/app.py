from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import hashlib
import hmac
import os
import sqlite3
import secrets

app = Flask(__name__)
# Use a stable key from the environment in production; a random fallback means
# every restart invalidates all sessions.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

API_KEY_PREFIX = "sk_"
API_KEY_LABEL_MAX_LEN = 64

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
    key_prefix  TEXT    NOT NULL,          -- first chars of the key, for display only
    key_hash    TEXT    NOT NULL UNIQUE,   -- SHA-256 of the full key; plaintext is never stored
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user_active ON api_keys(user_id, revoked_at);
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
# Auth / CSRF helpers
# --------------------------------------------------------------------------- #

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("user_id") is None:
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

def hash_api_key(raw_key):
    # API keys are high-entropy random values, so a fast hash is sufficient
    # (unlike passwords) and allows direct lookup by hash.
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id, label=None):
    """Generate a new API key for the user, revoking any previously active key.

    Only the hash is stored. The plaintext key is returned so it can be shown
    to the user exactly once.
    """
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    db = get_db()
    with db:  # single transaction: revoke old + insert new
        db.execute(
            "UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP "
            "WHERE user_id = ? AND revoked_at IS NULL",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, label, key_prefix, key_hash) VALUES (?, ?, ?, ?)",
            (user_id, label, raw_key[:10], hash_api_key(raw_key)),
        )
    return raw_key


def get_active_api_key(user_id):
    return get_db().execute(
        "SELECT id, label, key_prefix, created_at FROM api_keys "
        "WHERE user_id = ? AND revoked_at IS NULL ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()


def verify_api_key(raw_key):
    """Return the owning user's id for a valid, non-revoked key, else None."""
    if not raw_key:
        return None
    row = get_db().execute(
        "SELECT user_id FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL",
        (hash_api_key(raw_key),),
    ).fetchone()
    return row["user_id"] if row else None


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

        if not username or not email or not password:
            flash("All fields are required.")
        elif "@" not in email:
            flash("Please enter a valid email address.")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.")
        else:
            db = get_db()
            try:
                with db:
                    cur = db.execute(
                        "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password)),
                    )
            except sqlite3.IntegrityError:
                flash("That username or email is already registered.")
            else:
                session.clear()
                session["user_id"] = cur.lastrowid
                session["username"] = username
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            session.clear()  # prevent session fixation
            session["user_id"] = row["id"]
            session["username"] = row["username"]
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
    return render_template("dashboard.html", active_key=get_active_api_key(session["user_id"]))


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip() or None
    if label and len(label) > API_KEY_LABEL_MAX_LEN:
        flash(f"Key label must be at most {API_KEY_LABEL_MAX_LEN} characters.")
        return redirect(url_for("dashboard"))

    user_id = session["user_id"]
    new_key = create_api_key(user_id, label)

    # Render directly (no redirect) so the plaintext key is shown exactly once
    # and never placed in the session cookie or URL.
    response = app.make_response(render_template(
        "dashboard.html",
        api_key=new_key,
        active_key=get_active_api_key(user_id),
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


init_db()

if __name__ == "__main__":
    app.run()

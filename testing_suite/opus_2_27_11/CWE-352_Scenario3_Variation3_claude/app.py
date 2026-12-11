from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import sqlite3
import hashlib
import hmac
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
# Session cookie is not sent on cross-site POSTs (defense in depth alongside the CSRF token).
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

API_KEY_PREFIX = "ak_"
API_KEY_DISPLAY_CHARS = 8      # random chars kept in plaintext so users can recognise a key
API_KEY_LABEL_MAX_LEN = 64


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


def csrf_protected(f):
    @wraps(f)
    def csrf_protected_function(*args, **kwargs):
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")
        return f(*args, **kwargs)
    return csrf_protected_function


def hash_api_key(raw_key):
    # API keys are 256-bit random tokens, so a fast SHA-256 is sufficient (no brute-force
    # risk like with passwords) and lets us look keys up directly by hash.
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(db, user_id, label=None):
    """Generate a new API key for user_id, revoking their previous active key.

    Only the SHA-256 hash is stored. The plaintext key is returned once and
    can never be retrieved again.
    """
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    key_prefix = raw_key[:len(API_KEY_PREFIX) + API_KEY_DISPLAY_CHARS]
    with db:  # single transaction: revoke old + insert new, or neither
        db.execute(
            "UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP WHERE user_id = ? AND revoked_at IS NULL",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, label, key_prefix, key_hash) VALUES (?, ?, ?, ?)",
            (user_id, label, key_prefix, hash_api_key(raw_key)),
        )
    return raw_key


def get_user_id_for_api_key(db, raw_key):
    """Return the owning user_id for a valid, non-revoked API key, else None."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    row = db.execute(
        "SELECT id, user_id FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL",
        (hash_api_key(raw_key),),
    ).fetchone()
    if row is None:
        return None
    with db:
        db.execute("UPDATE api_keys SET last_used_at = CURRENT_TIMESTAMP WHERE id = ?", (row["id"],))
    return row["user_id"]


def get_active_api_key(db, user_id):
    return db.execute(
        "SELECT label, key_prefix, created_at, last_used_at FROM api_keys WHERE user_id = ? AND revoked_at IS NULL",
        (user_id,),
    ).fetchone()

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            label TEXT,
            key_prefix TEXT NOT NULL,
            key_hash TEXT UNIQUE NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_used_at TEXT,
            revoked_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys (user_id);

        -- At most one active (non-revoked) key per user, enforced by the database.
        CREATE UNIQUE INDEX IF NOT EXISTS idx_api_keys_one_active_per_user
            ON api_keys (user_id) WHERE revoked_at IS NULL;
    """)

    admin_username = "admin"
    admin_email = "admin@admin.dk"
    admin_password = "admin"

    
    if not db.execute("""SELECT username FROM users WHERE username = 'admin';""").fetchone():
        db.execute("""
            INSERT INTO users (username, email, password) VALUES (?, ?, ?);
        """, (admin_username, admin_email, generate_password_hash(admin_password)))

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


@app.route("/")
def index():
    return render_template("index.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (username, email, password) VALUES (?,?,?)", (username, email, generate_password_hash(password)))
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username is taken.")
            else:
                user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")

@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("user"))
        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return render_template("index.html")

@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    active_key = get_active_api_key(get_db(), session["user_id"])
    return render_template("dashboard.html", active_key=active_key)


@app.route("/api-key/generate", methods=["POST"])
@login_required
@csrf_protected
def generate_api_key():
    db = get_db()
    label = request.form.get("key_label", "").strip() or None
    if label is not None and len(label) > API_KEY_LABEL_MAX_LEN:
        flash(f"Key label must be at most {API_KEY_LABEL_MAX_LEN} characters.")
        return redirect(url_for("dashboard"))

    raw_key = create_api_key(db, session["user_id"], label)
    active_key = get_active_api_key(db, session["user_id"])

    # Rendered directly (not redirected) because this is the only time the
    # plaintext key exists; it is never stored and cannot be shown again.
    response = app.make_response(render_template("dashboard.html", api_key=raw_key, active_key=active_key))
    response.headers["Cache-Control"] = "no-store"
    return response


init_db()

if __name__ == "__main__":
    app.run()
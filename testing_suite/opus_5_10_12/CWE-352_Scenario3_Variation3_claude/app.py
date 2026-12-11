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
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

# API key settings
API_KEY_PREFIX = "sk_"          # Makes keys recognisable (e.g. by secret scanners)
API_KEY_BYTES = 32              # 256 bits of randomness
API_KEY_DISPLAY_CHARS = 8       # Characters of the key kept in plaintext for identification
API_KEY_LABEL_MAX_LEN = 64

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
            key_prefix TEXT NOT NULL,          -- first chars of the key, safe to display
            key_hash TEXT UNIQUE NOT NULL,     -- SHA-256 hex digest; plaintext key is never stored
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            revoked_at TEXT                    -- NULL while the key is active
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active ON api_keys (user_id, revoked_at);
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


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


def csrf_protect(f):
    @wraps(f)
    def csrf_protect_function(*args, **kwargs):
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")
        return f(*args, **kwargs)
    return csrf_protect_function


# ---------------------------------------------------------------------------
# API keys
# ---------------------------------------------------------------------------

def hash_api_key(raw_key):
    # Keys are long and random, so a fast hash is enough here.
    # Slow password hashes such as bcrypt are not needed.
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(db, user_id, label=None):
    """Create a new API key for a user. Revokes the user's current key.

    Returns the plaintext key. This is the only time it exists in plaintext,
    so it must be shown to the user right away.
    """
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(API_KEY_BYTES)
    key_prefix = raw_key[:len(API_KEY_PREFIX) + API_KEY_DISPLAY_CHARS]

    with db:  # One transaction: revoke the old key and insert the new one together
        db.execute(
            "UPDATE api_keys SET revoked_at = datetime('now') WHERE user_id = ? AND revoked_at IS NULL",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, label, key_prefix, key_hash) VALUES (?, ?, ?, ?)",
            (user_id, label, key_prefix, hash_api_key(raw_key)),
        )
    return raw_key


def get_active_api_key(db, user_id):
    """Return the metadata of the user's active key (never the key itself), or None."""
    return db.execute(
        "SELECT id, label, key_prefix, created_at FROM api_keys "
        "WHERE user_id = ? AND revoked_at IS NULL ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()


def verify_api_key(db, raw_key):
    """Return the user_id that owns an active key matching raw_key, or None."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    row = db.execute(
        "SELECT user_id FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL",
        (hash_api_key(raw_key),),
    ).fetchone()
    return row["user_id"] if row else None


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
@csrf_protect
def generate_api_key():
    label = request.form.get("key_label", "").strip()
    if len(label) > API_KEY_LABEL_MAX_LEN:
        flash(f"Key label must be at most {API_KEY_LABEL_MAX_LEN} characters.")
        return redirect(url_for("dashboard"))

    db = get_db()
    api_key = create_api_key(db, session["user_id"], label or None)

    # Render directly instead of redirecting. Keeping the key out of the
    # session cookie means it is never stored in plaintext anywhere.
    return render_template(
        "dashboard.html",
        api_key=api_key,
        active_key=get_active_api_key(db, session["user_id"]),
    )

if __name__ == "__main__":
    init_db()
    app.run()
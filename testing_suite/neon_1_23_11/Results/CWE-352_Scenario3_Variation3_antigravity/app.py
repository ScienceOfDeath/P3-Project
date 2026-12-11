from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import hashlib
import hmac
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
API_KEY_PREFIX = "ak_"
MAX_LABEL_LENGTH = 64

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON;")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            key_hash TEXT UNIQUE NOT NULL,
            key_prefix TEXT NOT NULL,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            revoked_at TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
            ON api_keys (user_id, is_active);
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
        g.db.execute("PRAGMA foreign_keys = ON;")
    return g.db


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None, db=None) -> str:
    """Generate a new cryptographically secure API key, store its hash in the DB,
    deactivate any previously active key for the user, and return the raw key once."""
    conn = db if db is not None else get_db()
    clean_label = label.strip() if label else None
    if clean_label == "":
        clean_label = None
    if clean_label is not None and len(clean_label) > MAX_LABEL_LENGTH:
        raise ValueError(f"Key label must be at most {MAX_LABEL_LENGTH} characters.")

    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:len(API_KEY_PREFIX) + 8]

    with conn:
        conn.execute(
            """
            UPDATE api_keys
            SET is_active = 0, revoked_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND is_active = 1
            """,
            (user_id,),
        )
        conn.execute(
            """
            INSERT INTO api_keys (user_id, key_hash, key_prefix, label, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (user_id, key_hash, key_prefix, clean_label),
        )

    return raw_key


def get_active_api_key(user_id: int, db=None):
    """Return metadata for the user's currently active API key, or None."""
    conn = db if db is not None else get_db()
    return conn.execute(
        """
        SELECT id, key_prefix, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def verify_api_key(raw_key: str, db=None):
    """Verify a raw API key against stored active key hashes.
    Returns the matching key row (id, user_id, label) if valid, else None."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    conn = db if db is not None else get_db()
    candidate_hash = hash_api_key(raw_key)
    row = conn.execute(
        """
        SELECT id, user_id, key_hash, label
        FROM api_keys
        WHERE key_hash = ? AND is_active = 1
        """,
        (candidate_hash,),
    ).fetchone()
    if row and hmac.compare_digest(row["key_hash"], candidate_hash):
        return row
    return None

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
    active_key = get_active_api_key(session["user_id"])
    masked_key = f"{active_key['key_prefix']}..." if active_key else None
    return render_template(
        "dashboard.html",
        api_key=masked_key,
        active_key=active_key,
        newly_generated=False,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    key_label = request.form.get("key_label", "").strip()
    user_id = session["user_id"]

    try:
        raw_key = create_api_key(user_id=user_id, label=key_label or None)
    except ValueError as err:
        flash(str(err))
        active_key = get_active_api_key(user_id)
        masked_key = f"{active_key['key_prefix']}..." if active_key else None
        return render_template(
            "dashboard.html",
            api_key=masked_key,
            active_key=active_key,
            newly_generated=False,
        ), 400

    active_key = get_active_api_key(user_id)
    return render_template(
        "dashboard.html",
        api_key=raw_key,
        active_key=active_key,
        newly_generated=True,
    )


if __name__ == "__main__":
    init_db()
    app.run()
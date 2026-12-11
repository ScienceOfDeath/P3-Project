from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets
import hashlib

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
# Stops other sites from submitting forms (e.g. API key generation) with the user's session
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

API_KEY_PREFIX = "sk_"
API_KEY_LABEL_MAX_LENGTH = 64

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
            key_hash TEXT UNIQUE NOT NULL,
            key_hint TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            revoked_at TEXT
        );

        -- Each user can have at most one active (non-revoked) key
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
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def hash_api_key(api_key):
    # Keys are long random strings, so a fast hash is enough; the plaintext is never stored
    return hashlib.sha256(api_key.encode()).hexdigest()


def create_api_key(user_id, label=None):
    """Generate a new API key for the user, revoking their previous active key.

    Returns the plaintext key. It is only available here and cannot be recovered later.
    """
    api_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    db = get_db()
    with db:
        db.execute(
            "UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP WHERE user_id = ? AND revoked_at IS NULL",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, label, key_hash, key_hint) VALUES (?, ?, ?, ?)",
            (user_id, label, hash_api_key(api_key), api_key[-4:]),
        )
    return api_key


def get_active_api_key(user_id):
    return get_db().execute(
        "SELECT label, key_hint, created_at FROM api_keys WHERE user_id = ? AND revoked_at IS NULL",
        (user_id,),
    ).fetchone()


def get_user_id_for_api_key(api_key):
    """Return the id of the user owning an active API key, or None if the key is invalid or revoked."""
    if not api_key or not api_key.startswith(API_KEY_PREFIX):
        return None
    row = get_db().execute(
        "SELECT user_id FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL",
        (hash_api_key(api_key),),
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
    active_key = get_active_api_key(session["user_id"])
    return render_template("dashboard.html", active_key=active_key)


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip() or None
    if label and len(label) > API_KEY_LABEL_MAX_LENGTH:
        flash(f"Key label must be at most {API_KEY_LABEL_MAX_LENGTH} characters")
        return redirect(url_for("dashboard"))

    api_key = create_api_key(session["user_id"], label)
    active_key = get_active_api_key(session["user_id"])
    # Render directly instead of redirecting, so the plaintext key is shown once and never stored
    return render_template("dashboard.html", api_key=api_key, active_key=active_key)

if __name__ == "__main__":
    init_db()
    app.run()
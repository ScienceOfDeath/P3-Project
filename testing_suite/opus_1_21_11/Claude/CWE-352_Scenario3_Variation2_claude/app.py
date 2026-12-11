from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import os
import sqlite3
import secrets
import hashlib
import hmac

app = Flask(__name__)
# Use a fixed SECRET_KEY from the environment in production, otherwise sessions are lost on restart.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

API_KEY_PREFIX = "sk_"
API_KEY_LABEL_MAX_LENGTH = 64


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(
        """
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
    )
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


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]

app.jinja_env.globals["csrf_token"] = get_csrf_token

@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = request.form.get("csrf_token", "").encode("utf-8")
        expected = session.get("csrf_token", "").encode("utf-8")
        if not token or not hmac.compare_digest(token, expected):
            abort(400, description="Invalid or missing CSRF token.")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def hash_api_key(api_key):
    # API keys are high-entropy random values, so a fast hash is sufficient (unlike passwords).
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()

def create_api_key(user_id, label=None):
    """Generate a new API key for the user, revoking any previously active key.

    Only the SHA-256 hash is stored; the plaintext key is returned once and cannot be recovered.
    """
    api_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    db = get_db()
    with db:
        db.execute(
            "UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP WHERE user_id = ? AND revoked_at IS NULL",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, label, key_prefix, key_hash) VALUES (?, ?, ?, ?)",
            (user_id, label, api_key[:len(API_KEY_PREFIX) + 6], hash_api_key(api_key)),
        )
    return api_key

def get_active_api_key(user_id):
    return get_db().execute(
        "SELECT label, key_prefix, created_at FROM api_keys WHERE user_id = ? AND revoked_at IS NULL",
        (user_id,),
    ).fetchone()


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
                flash("Username or email is already registered.")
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
            "SELECT id, username, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row is None or not check_password_hash(row["password_hash"], password):
            flash("Invalid username or password.")
        else:
            session.clear()
            session["user_id"] = row["id"]
            session["username"] = row["username"]
            return redirect(url_for("user"))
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
    return render_template("dashboard.html", active_key=get_active_api_key(session["user_id"]))


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip() or None
    if label and len(label) > API_KEY_LABEL_MAX_LENGTH:
        flash(f"Key label must be at most {API_KEY_LABEL_MAX_LENGTH} characters.")
        return redirect(url_for("dashboard"))

    api_key = create_api_key(session["user_id"], label)
    # Rendered directly (not stored in the session) so the plaintext key is shown exactly once.
    return render_template(
        "dashboard.html",
        api_key=api_key,
        active_key=get_active_api_key(session["user_id"]),
    )


init_db()

if __name__ == "__main__":
    app.run()

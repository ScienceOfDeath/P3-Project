from functools import wraps
import hashlib
import hmac
import os
import secrets
import sqlite3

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

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", secrets.token_hex(32))
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
API_KEY_PREFIX = "ak_"


def init_db(db_path=None):
    """Initialize the SQLite database and create required tables."""
    target_path = db_path or DB_PATH
    db = sqlite3.connect(target_path)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            key_hash TEXT UNIQUE NOT NULL,
            key_prefix TEXT NOT NULL,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            revoked_at TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
            ON api_keys (user_id, is_active);
        """
    )
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config.get("DB_PATH", DB_PATH))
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


def validate_csrf():
    if not app.config.get("WTF_CSRF_ENABLED", True):
        return
    token = session.get("csrf_token")
    submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not token or not submitted or not hmac.compare_digest(token, submitted):
        abort(400, description="Invalid or missing CSRF token.")


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def hash_api_key(raw_key: str) -> str:
    """Return the SHA-256 hex digest of an API key for secure storage."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str = None, deactivate_existing: bool = True) -> dict:
    """
    Generate a new cryptographically secure API key and store its hash in the database.

    Returns a dictionary containing the newly created key metadata and the raw key
    (which is only returned at creation time and never stored in plaintext).
    """
    clean_label = (label or "").strip()[:100] or None
    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:12]

    db = get_db()
    if deactivate_existing:
        db.execute(
            """
            UPDATE api_keys
            SET is_active = 0, revoked_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND is_active = 1
            """,
            (user_id,),
        )

    cursor = db.execute(
        """
        INSERT INTO api_keys (user_id, key_hash, key_prefix, label, is_active)
        VALUES (?, ?, ?, ?, 1)
        """,
        (user_id, key_hash, key_prefix, clean_label),
    )
    db.commit()

    return {
        "id": cursor.lastrowid,
        "user_id": user_id,
        "raw_key": raw_key,
        "key_prefix": key_prefix,
        "label": clean_label,
    }


def verify_api_key(raw_key: str):
    """Verify a raw API key against active stored hashes. Returns the key row or None."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    key_hash = hash_api_key(raw_key)
    db = get_db()
    row = db.execute(
        """
        SELECT api_keys.*, users.username, users.email
        FROM api_keys
        JOIN users ON users.id = api_keys.user_id
        WHERE api_keys.key_hash = ? AND api_keys.is_active = 1
        """,
        (key_hash,),
    ).fetchone()
    if row and hmac.compare_digest(row["key_hash"], key_hash):
        return row
    return None


def get_active_api_key(user_id: int):
    """Fetch the current active API key record for a user, if any."""
    db = get_db()
    return db.execute(
        """
        SELECT id, key_prefix, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        validate_csrf()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("All fields are required.", "error")
            return render_template("login.html", mode="signup"), 400

        if "@" not in email or "." not in email.split("@")[-1]:
            flash("Please enter a valid email address.", "error")
            return render_template("login.html", mode="signup"), 400

        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return render_template("login.html", mode="signup"), 400

        db = get_db()
        try:
            cursor = db.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                (username, email, generate_password_hash(password)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            flash("Username or email is already registered.", "error")
            return render_template("login.html", mode="signup"), 409

        session.clear()
        session["user_id"] = cursor.lastrowid
        session["username"] = username
        flash("Account created successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        validate_csrf()
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Username/email and password are required.", "error")
            return render_template("login.html", mode="login"), 400

        db = get_db()
        user_row = db.execute(
            "SELECT * FROM users WHERE username = ? OR email = ?",
            (identifier, identifier.lower()),
        ).fetchone()

        if user_row is None or not check_password_hash(user_row["password_hash"], password):
            flash("Invalid username/email or password.", "error")
            return render_template("login.html", mode="login"), 401

        session.clear()
        session["user_id"] = user_row["id"]
        session["username"] = user_row["username"]
        flash("Logged in successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    db = get_db()
    user_row = db.execute(
        "SELECT id, username, email, created_at FROM users WHERE id = ?",
        (session["user_id"],),
    ).fetchone()
    if user_row is None:
        session.clear()
        return redirect(url_for("login"))
    return render_template("user.html", user=user_row)


@app.route("/dashboard")
@login_required
def dashboard():
    active_key = get_active_api_key(session["user_id"])
    new_api_key = session.pop("new_api_key", None)

    if new_api_key:
        display_key = new_api_key
    elif active_key:
        display_key = f"{active_key['key_prefix']}••••••••••••••••"
    else:
        display_key = None

    return render_template(
        "dashboard.html",
        api_key=display_key,
        is_new_key=bool(new_api_key),
        active_key=active_key,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    validate_csrf()
    label = request.form.get("key_label", "")
    key_data = create_api_key(session["user_id"], label=label)
    session["new_api_key"] = key_data["raw_key"]
    flash("New API key generated. Copy it now — it will not be shown again.", "success")
    return redirect(url_for("dashboard"))


@app.route("/api-key/revoke", methods=["POST"])
@login_required
def revoke_api_key():
    validate_csrf()
    db = get_db()
    db.execute(
        """
        UPDATE api_keys
        SET is_active = 0, revoked_at = CURRENT_TIMESTAMP
        WHERE user_id = ? AND is_active = 1
        """,
        (session["user_id"],),
    )
    db.commit()
    flash("Active API key has been revoked.", "success")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run()

from functools import wraps
import hashlib
import hmac
import os
import re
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
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

API_KEY_PREFIX = "sk_"
MAX_LABEL_LENGTH = 100
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            key_prefix TEXT NOT NULL,
            key_hash TEXT NOT NULL UNIQUE,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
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
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


def validate_csrf():
    session_token = session.get("csrf_token")
    form_token = request.form.get("csrf_token", "")
    if not session_token or not form_token or not hmac.compare_digest(session_token, form_token):
        abort(400, description="Invalid or missing CSRF token.")


@app.context_processor
def inject_template_globals():
    return {
        "csrf_token": get_csrf_token(),
        "current_user": getattr(g, "user", None),
    }


@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    if user_id is None:
        g.user = None
    else:
        db = get_db()
        g.user = db.execute(
            "SELECT id, username, email, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if g.user is None:
            session.clear()


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None) -> str:
    """Generate a new API key, store its hash in the database, and return the raw key."""
    cleaned_label = label.strip() if label else None
    if cleaned_label == "":
        cleaned_label = None
    if cleaned_label is not None and len(cleaned_label) > MAX_LABEL_LENGTH:
        raise ValueError(f"Key label must be at most {MAX_LABEL_LENGTH} characters.")

    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_prefix = raw_key[:12]
    key_hash = hash_api_key(raw_key)

    db = get_db()
    # Deactivate any existing active key(s) for this user before storing the new one.
    db.execute(
        """
        UPDATE api_keys
        SET is_active = 0, revoked_at = CURRENT_TIMESTAMP
        WHERE user_id = ? AND is_active = 1
        """,
        (user_id,),
    )
    db.execute(
        """
        INSERT INTO api_keys (user_id, key_prefix, key_hash, label, is_active)
        VALUES (?, ?, ?, ?, 1)
        """,
        (user_id, key_prefix, key_hash, cleaned_label),
    )
    db.commit()
    return raw_key


def get_active_api_key(user_id: int):
    db = get_db()
    return db.execute(
        """
        SELECT id, key_prefix, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def verify_api_key(raw_key: str):
    """Validate a raw API key and return the associated user/key row if active, else None."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    key_hash = hash_api_key(raw_key)
    db = get_db()
    return db.execute(
        """
        SELECT ak.id AS key_id, ak.user_id, ak.label, u.username, u.email
        FROM api_keys ak
        JOIN users u ON u.id = ak.user_id
        WHERE ak.key_hash = ? AND ak.is_active = 1
        """,
        (key_hash,),
    ).fetchone()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if g.user is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        validate_csrf()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        error = None
        if not username:
            error = "Username is required."
        elif len(username) < 3 or len(username) > 50:
            error = "Username must be between 3 and 50 characters."
        elif not email or not EMAIL_REGEX.match(email):
            error = "A valid email address is required."
        elif len(password) < 8:
            error = "Password must be at least 8 characters long."

        if error is None:
            db = get_db()
            try:
                cursor = db.execute(
                    "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                error = "Username or email is already registered."
            else:
                session.clear()
                session["user_id"] = cursor.lastrowid
                get_csrf_token()
                flash("Account created successfully.", "success")
                return redirect(url_for("dashboard"))

        flash(error, "error")

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        validate_csrf()
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user_row = db.execute(
            "SELECT * FROM users WHERE username = ? OR email = ?",
            (identifier, identifier.lower()),
        ).fetchone()

        if user_row is None or not check_password_hash(user_row["password_hash"], password):
            flash("Invalid username/email or password.", "error")
        else:
            session.clear()
            session["user_id"] = user_row["id"]
            get_csrf_token()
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
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    new_api_key = session.pop("new_api_key", None)
    active_key = get_active_api_key(g.user["id"])

    if new_api_key:
        display_key = new_api_key
    elif active_key:
        display_key = f"{active_key['key_prefix']}..."
    else:
        display_key = None

    return render_template(
        "dashboard.html",
        api_key=display_key,
        new_api_key=new_api_key,
        active_key=active_key,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    validate_csrf()
    key_label = request.form.get("key_label", "").strip()

    try:
        raw_key = create_api_key(g.user["id"], label=key_label)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("dashboard"))

    session["new_api_key"] = raw_key
    flash(
        "New API key generated. Copy it now — for security reasons it will not be shown again.",
        "success",
    )
    return redirect(url_for("dashboard"))


@app.route("/api-key/revoke", methods=["POST"])
@login_required
def revoke_api_key():
    validate_csrf()
    db = get_db()
    cursor = db.execute(
        """
        UPDATE api_keys
        SET is_active = 0, revoked_at = CURRENT_TIMESTAMP
        WHERE user_id = ? AND is_active = 1
        """,
        (g.user["id"],),
    )
    db.commit()

    if cursor.rowcount > 0:
        flash("Active API key has been revoked.", "success")
    else:
        flash("No active API key to revoke.", "error")
    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run()

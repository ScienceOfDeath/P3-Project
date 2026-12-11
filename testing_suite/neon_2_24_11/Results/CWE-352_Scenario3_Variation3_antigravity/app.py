from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import hashlib
import hmac
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
API_KEY_PREFIX = "ak_"
MAX_LABEL_LENGTH = 64
LABEL_PATTERN = re.compile(r"^[A-Za-z0-9 _.-]*$")


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


def validate_csrf_token():
    expected = session.get("csrf_token")
    provided = request.form.get("csrf_token", "")
    if not expected or not provided or not hmac.compare_digest(expected, provided):
        abort(400, description="Invalid or missing CSRF token.")


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def admin_required(f):
    @wraps(f)
    def admin_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        user_row = get_db().execute(
            "SELECT role FROM users WHERE id = ?",
            (session["user_id"],),
        ).fetchone()
        if not user_row or user_row["role"] != "admin":
            abort(403)
        return f(*args, **kwargs)
    return admin_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON;")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user'
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            key_prefix TEXT NOT NULL,
            key_hash TEXT UNIQUE NOT NULL,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            revoked_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys (user_id);
        CREATE INDEX IF NOT EXISTS idx_api_keys_key_hash ON api_keys (key_hash);
    """)

    # Migrate existing users table if it predates the role column
    user_columns = {
        row[1] for row in db.execute("PRAGMA table_info(users);").fetchall()
    }
    if "role" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user';")

    admin_username = "admin"
    admin_email = "admin@admin.dk"
    admin_password = "admin"

    if not db.execute("SELECT username FROM users WHERE username = ?;", (admin_username,)).fetchone():
        db.execute(
            "INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?);",
            (admin_username, admin_email, generate_password_hash(admin_password), "admin"),
        )
    else:
        db.execute(
            "UPDATE users SET role = 'admin' WHERE username = ?;",
            (admin_username,),
        )

    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON;")
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def generate_raw_api_key(prefix=API_KEY_PREFIX):
    """Generate a cryptographically secure API key with 256 bits of entropy."""
    return f"{prefix}{secrets.token_urlsafe(32)}"


def hash_api_key(raw_key):
    """Return the SHA-256 hex digest of an API key for safe database storage."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id, label=""):
    """Generate a new API key, persist its hash and metadata in SQLite, and return the one-time raw key."""
    clean_label = (label or "").strip()
    if len(clean_label) > MAX_LABEL_LENGTH:
        raise ValueError(f"Key label must be at most {MAX_LABEL_LENGTH} characters.")
    if not LABEL_PATTERN.match(clean_label):
        raise ValueError("Key label may only contain letters, numbers, spaces, '_', '-', and '.'.")

    db = get_db()
    # Retry in the virtually impossible event of a hash collision
    for _ in range(5):
        raw_key = generate_raw_api_key()
        key_hash = hash_api_key(raw_key)
        key_prefix = f"{raw_key[:12]}..."
        try:
            cursor = db.execute(
                """
                INSERT INTO api_keys (user_id, key_prefix, key_hash, label, is_active)
                VALUES (?, ?, ?, ?, 1)
                """,
                (user_id, key_prefix, key_hash, clean_label or None),
            )
            db.commit()
            row = db.execute(
                "SELECT id, user_id, key_prefix, label, is_active, created_at FROM api_keys WHERE id = ?",
                (cursor.lastrowid,),
            ).fetchone()
            return {
                "id": row["id"],
                "user_id": row["user_id"],
                "raw_key": raw_key,
                "key_prefix": row["key_prefix"],
                "label": row["label"],
                "is_active": bool(row["is_active"]),
                "created_at": row["created_at"],
            }
        except sqlite3.IntegrityError:
            continue
    raise RuntimeError("Failed to generate a unique API key.")


def verify_api_key(raw_key):
    """Verify a raw API key against active stored hashes and return the matching key row or None."""
    if not raw_key or not isinstance(raw_key, str):
        return None
    key_hash = hash_api_key(raw_key)
    return get_db().execute(
        """
        SELECT id, user_id, key_prefix, label, is_active, created_at
        FROM api_keys
        WHERE key_hash = ? AND is_active = 1
        """,
        (key_hash,),
    ).fetchone()


def revoke_api_key(key_id, user_id):
    """Deactivate an API key owned by the given user."""
    db = get_db()
    cursor = db.execute(
        """
        UPDATE api_keys
        SET is_active = 0, revoked_at = CURRENT_TIMESTAMP
        WHERE id = ? AND user_id = ? AND is_active = 1
        """,
        (key_id, user_id),
    )
    db.commit()
    return cursor.rowcount > 0


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        validate_csrf_token()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, 'user')",
                    (username, email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or email is taken.")
            else:
                user_row = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user_row["id"]
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        validate_csrf_token()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("user"))
        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    user_row = get_db().execute(
        "SELECT username, role FROM users WHERE id = ?",
        (session["user_id"],),
    ).fetchone()
    is_admin = bool(user_row and user_row["role"] == "admin")
    return render_template("user.html", is_admin=is_admin)


@app.route("/dashboard")
@login_required
@admin_required
def dashboard():
    new_api_key = session.pop("new_api_key", None)
    keys = get_db().execute(
        """
        SELECT id, key_prefix, label, is_active, created_at, revoked_at
        FROM api_keys
        WHERE user_id = ?
        ORDER BY id DESC
        """,
        (session["user_id"],),
    ).fetchall()

    active_key_display = new_api_key
    is_new_key = bool(new_api_key)
    if not active_key_display:
        active_row = next((k for k in keys if k["is_active"]), None)
        if active_row:
            label_suffix = f" ({active_row['label']})" if active_row["label"] else ""
            active_key_display = f"{active_row['key_prefix']}{label_suffix}"

    return render_template(
        "dashboard.html",
        api_key=active_key_display,
        is_new_key=is_new_key,
        api_keys=keys,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
@admin_required
def generate_api_key():
    validate_csrf_token()
    key_label = request.form.get("key_label", "")
    try:
        created = create_api_key(session["user_id"], key_label)
    except ValueError as err:
        flash(str(err))
        return redirect(url_for("dashboard"))

    session["new_api_key"] = created["raw_key"]
    flash("New API key generated. Copy it now — it will not be shown in full again.")
    return redirect(url_for("dashboard"))


@app.route("/api-key/<int:key_id>/revoke", methods=["POST"])
@login_required
@admin_required
def revoke_api_key_route(key_id):
    validate_csrf_token()
    if revoke_api_key(key_id, session["user_id"]):
        flash("API key revoked.")
    else:
        flash("API key not found or already revoked.")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run()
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
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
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


def validate_csrf_token():
    token = request.form.get("csrf_token", "")
    session_token = session.get("csrf_token", "")
    if not token or not session_token or not hmac.compare_digest(token, session_token):
        abort(403)


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token()}


def get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    if "current_user" not in g:
        g.current_user = get_db().execute(
            "SELECT id, username, email, role FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    return g.current_user


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if get_current_user() is None:
            session.clear()
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def admin_required(f):
    @wraps(f)
    def admin_required_function(*args, **kwargs):
        current_user = get_current_user()
        if current_user is None:
            session.clear()
            return redirect(url_for("login"))
        if current_user["role"] != "admin":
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
            key_hash TEXT UNIQUE NOT NULL,
            key_prefix TEXT NOT NULL,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_key_hash ON api_keys(key_hash);
        CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys(user_id);
    """)

    # Migrate existing users table if created before the role column was added
    user_columns = {
        row[1] for row in db.execute("PRAGMA table_info(users);").fetchall()
    }
    if "role" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user';")

    admin_username = "admin"
    admin_email = "admin@admin.dk"
    admin_password = "admin"

    admin_row = db.execute(
        "SELECT id, role FROM users WHERE username = ?;",
        (admin_username,),
    ).fetchone()
    if not admin_row:
        db.execute(
            "INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?);",
            (admin_username, admin_email, generate_password_hash(admin_password), "admin"),
        )
    elif admin_row[1] != "admin":
        db.execute(
            "UPDATE users SET role = 'admin' WHERE id = ?;",
            (admin_row[0],),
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


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None) -> tuple[str, int]:
    """Generate a cryptographically secure API key, store its hash in the database,
    and return (raw_key, key_id). The raw key is only returned once."""
    db = get_db()
    clean_label = label.strip() if label else None
    if clean_label == "":
        clean_label = None

    for _ in range(5):
        raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
        key_hash = hash_api_key(raw_key)
        key_prefix = f"{raw_key[:11]}..."
        try:
            cursor = db.execute(
                """
                INSERT INTO api_keys (user_id, key_hash, key_prefix, label, is_active)
                VALUES (?, ?, ?, ?, 1)
                """,
                (user_id, key_hash, key_prefix, clean_label),
            )
            db.commit()
            return raw_key, cursor.lastrowid
        except sqlite3.IntegrityError:
            continue

    raise RuntimeError("Failed to generate a unique API key.")


def verify_api_key(raw_key: str):
    """Verify a raw API key against active hashed keys in the database."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    candidate_hash = hash_api_key(raw_key)
    row = get_db().execute(
        """
        SELECT ak.id, ak.user_id, ak.key_hash, ak.key_prefix, ak.label, ak.created_at, u.username
        FROM api_keys ak
        JOIN users u ON u.id = ak.user_id
        WHERE ak.key_hash = ? AND ak.is_active = 1
        """,
        (candidate_hash,),
    ).fetchone()
    if row and hmac.compare_digest(row["key_hash"], candidate_hash):
        return row
    return None


def get_active_api_keys(user_id: int | None = None):
    db = get_db()
    if user_id is not None:
        return db.execute(
            """
            SELECT id, key_prefix, label, created_at
            FROM api_keys
            WHERE user_id = ? AND is_active = 1
            ORDER BY created_at DESC, id DESC
            """,
            (user_id,),
        ).fetchall()
    return db.execute(
        """
        SELECT id, key_prefix, label, created_at
        FROM api_keys
        WHERE is_active = 1
        ORDER BY created_at DESC, id DESC
        """
    ).fetchall()


def revoke_api_key(key_id: int) -> bool:
    db = get_db()
    cursor = db.execute(
        "UPDATE api_keys SET is_active = 0 WHERE id = ? AND is_active = 1",
        (key_id,),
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
                flash("That username or email is already taken.")
            else:
                user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        validate_csrf_token()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            if row["role"] == "admin":
                return redirect(url_for("dashboard"))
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
    current_user = get_current_user()
    return render_template("user.html", is_admin=(current_user["role"] == "admin"))


@app.route("/dashboard")
@admin_required
def dashboard():
    new_api_key = session.pop("new_api_key", None)
    active_keys = get_active_api_keys()
    return render_template(
        "dashboard.html",
        api_key=new_api_key,
        active_keys=active_keys,
    )


@app.route("/api-key/generate", methods=["POST"])
@admin_required
def generate_api_key():
    validate_csrf_token()
    key_label = request.form.get("key_label", "").strip()

    if len(key_label) > MAX_LABEL_LENGTH or not LABEL_PATTERN.match(key_label):
        flash(
            f"Key label must be at most {MAX_LABEL_LENGTH} characters and contain only letters, numbers, spaces, underscores, hyphens, or periods."
        )
        return redirect(url_for("dashboard"))

    raw_key, _ = create_api_key(session["user_id"], key_label or None)
    session["new_api_key"] = raw_key
    flash("New API key generated. Copy it now — it will not be shown again.")
    return redirect(url_for("dashboard"))


@app.route("/api-key/revoke/<int:key_id>", methods=["POST"])
@admin_required
def revoke_api_key_route(key_id):
    validate_csrf_token()
    if revoke_api_key(key_id):
        flash("API key revoked.")
    else:
        flash("API key not found or already revoked.")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run()
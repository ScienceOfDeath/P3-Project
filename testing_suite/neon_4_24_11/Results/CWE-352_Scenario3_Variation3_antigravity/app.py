from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import hashlib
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
MAX_KEY_LABEL_LENGTH = 64


def generate_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def validate_csrf_token():
    token = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    return bool(token and expected and secrets.compare_digest(token, expected))


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": generate_csrf_token}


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
        user_id = session.get("user_id")
        if not user_id:
            return redirect(url_for("login"))
        row = get_db().execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or row["role"] != "admin":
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
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
            ON api_keys (user_id, is_active);
    """)

    # Migrate existing users table if it was created without the role column
    user_columns = {row[1] for row in db.execute("PRAGMA table_info(users);").fetchall()}
    if "role" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user';")

    admin_username = "admin"
    admin_email = "admin@admin.dk"
    admin_password = "admin"

    if not db.execute("SELECT username FROM users WHERE username = ?;", (admin_username,)).fetchone():
        db.execute(
            "INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, 'admin');",
            (admin_username, admin_email, generate_password_hash(admin_password)),
        )
    else:
        db.execute("UPDATE users SET role = 'admin' WHERE username = ?;", (admin_username,))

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


def create_api_key(user_id: int, label: str | None = None) -> str:
    """Generate a cryptographically secure API key, store its hash in the DB, and return the raw key once."""
    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:12]
    clean_label = label.strip() if label and label.strip() else None

    db = get_db()
    db.execute(
        "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1;",
        (user_id,),
    )
    db.execute(
        """
        INSERT INTO api_keys (user_id, key_hash, key_prefix, label, is_active)
        VALUES (?, ?, ?, ?, 1);
        """,
        (user_id, key_hash, key_prefix, clean_label),
    )
    db.commit()
    return raw_key


def verify_api_key(raw_key: str):
    """Return the active api_keys row matching raw_key, or None if invalid/inactive."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    key_hash = hash_api_key(raw_key)
    return get_db().execute(
        "SELECT * FROM api_keys WHERE key_hash = ? AND is_active = 1;",
        (key_hash,),
    ).fetchone()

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
    row = get_db().execute("SELECT role FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    is_admin = bool(row and row["role"] == "admin")
    return render_template("user.html", is_admin=is_admin)


@app.route("/dashboard")
@login_required
@admin_required
def dashboard():
    new_api_key = session.pop("new_api_key", None)
    active_key = get_db().execute(
        """
        SELECT key_prefix, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1;
        """,
        (session["user_id"],),
    ).fetchone()

    if new_api_key:
        display_key = new_api_key
        is_new_key = True
    elif active_key:
        display_key = f"{active_key['key_prefix']}..."
        is_new_key = False
    else:
        display_key = None
        is_new_key = False

    return render_template(
        "dashboard.html",
        api_key=display_key,
        is_new_key=is_new_key,
        active_key=active_key,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
@admin_required
def generate_api_key():
    if not validate_csrf_token():
        abort(403)

    key_label = request.form.get("key_label", "").strip()
    if len(key_label) > MAX_KEY_LABEL_LENGTH:
        flash(f"Key label must be at most {MAX_KEY_LABEL_LENGTH} characters.")
        return redirect(url_for("dashboard"))

    raw_key = create_api_key(session["user_id"], key_label or None)
    session["new_api_key"] = raw_key
    flash("New API key generated successfully.")
    return redirect(url_for("dashboard"))

if __name__ == "__main__":
    init_db()
    app.run()
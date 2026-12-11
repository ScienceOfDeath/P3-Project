from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import hashlib
import hmac
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
API_KEY_PREFIX = "sk_"
MAX_KEY_LABEL_LENGTH = 64


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def validate_csrf():
    session_token = session.get("csrf_token", "")
    form_token = request.form.get("csrf_token", "")
    if not session_token or not form_token or not hmac.compare_digest(session_token, form_token):
        abort(403)


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token()}


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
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
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def admin_required(f):
    @wraps(f)
    def admin_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        current_user = get_current_user()
        if not current_user or current_user["role"] != "admin":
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
            label TEXT,
            key_prefix TEXT NOT NULL,
            key_hash TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
    """)

    # Migrate existing users table if created before the role column existed
    columns = {row[1] for row in db.execute("PRAGMA table_info(users);").fetchall()}
    if "role" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user';")

    admin_username = "admin"
    admin_email = "admin@admin.dk"
    admin_password = "admin"

    if not db.execute("SELECT id FROM users WHERE username = ?;", (admin_username,)).fetchone():
        db.execute(
            "INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?);",
            (admin_username, admin_email, generate_password_hash(admin_password), "admin"),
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


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None) -> tuple[str, sqlite3.Row]:
    clean_label = label.strip() if label else None
    if clean_label == "":
        clean_label = None
    if clean_label and len(clean_label) > MAX_KEY_LABEL_LENGTH:
        raise ValueError(f"Key label must be {MAX_KEY_LABEL_LENGTH} characters or fewer.")

    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_prefix = raw_key[:11]
    key_hash = hash_api_key(raw_key)

    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO api_keys (user_id, label, key_prefix, key_hash)
        VALUES (?, ?, ?, ?)
        """,
        (user_id, clean_label, key_prefix, key_hash),
    )
    db.commit()

    record = db.execute(
        """
        SELECT id, user_id, label, key_prefix, created_at, is_active
        FROM api_keys
        WHERE id = ?
        """,
        (cursor.lastrowid,),
    ).fetchone()

    return raw_key, record


def verify_api_key(raw_key: str):
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    candidate_hash = hash_api_key(raw_key)
    row = get_db().execute(
        """
        SELECT id, user_id, label, key_prefix, key_hash, created_at, is_active
        FROM api_keys
        WHERE key_hash = ? AND is_active = 1
        """,
        (candidate_hash,),
    ).fetchone()
    if row and hmac.compare_digest(row["key_hash"], candidate_hash):
        return row
    return None


def get_active_api_keys():
    return get_db().execute(
        """
        SELECT id, user_id, label, key_prefix, created_at, is_active
        FROM api_keys
        WHERE is_active = 1
        ORDER BY created_at DESC, id DESC
        """
    ).fetchall()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        validate_csrf()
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
                user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        validate_csrf()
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
    return render_template("index.html")


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/dashboard")
@admin_required
def dashboard():
    active_keys = get_active_api_keys()
    current_key_display = f"{active_keys[0]['key_prefix']}..." if active_keys else None
    return render_template(
        "dashboard.html",
        api_key=current_key_display,
        is_new_key=False,
        api_keys=active_keys,
    )


@app.route("/api-key/generate", methods=["POST"])
@admin_required
def generate_api_key():
    validate_csrf()
    key_label = request.form.get("key_label", "").strip()

    try:
        raw_key, _ = create_api_key(session["user_id"], key_label)
    except ValueError as exc:
        flash(str(exc))
        return redirect(url_for("dashboard"))

    active_keys = get_active_api_keys()
    return render_template(
        "dashboard.html",
        api_key=raw_key,
        is_new_key=True,
        api_keys=active_keys,
    )


@app.route("/api-key/<int:key_id>/revoke", methods=["POST"])
@admin_required
def revoke_api_key(key_id):
    validate_csrf()
    db = get_db()
    db.execute("UPDATE api_keys SET is_active = 0 WHERE id = ?", (key_id,))
    db.commit()
    flash("API key revoked.")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run()

import hashlib
import os
import secrets
import sqlite3

from flask import (
    Flask, abort, flash, g, make_response, redirect, render_template, request,
    session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MAX_KEY_LABEL_LENGTH = 100


def init_db():
    with app.app_context():
        get_db().executescript("""
            BEGIN;
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                key_hash TEXT NOT NULL UNIQUE,
                key_suffix TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                revoked_at TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS api_keys_one_active_per_user
                ON api_keys(user_id) WHERE revoked_at IS NULL;
            COMMIT;
        """)


@app.cli.command("init-db")
def init_db_command():
    init_db()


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


@app.before_request
def load_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username FROM users WHERE id = ?", (user_id,)
        ).fetchone()


@app.template_global()
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def validate_csrf():
    expected_token = session.get("csrf_token")
    submitted_token = request.form.get("csrf_token", "")
    if not expected_token or not secrets.compare_digest(
        expected_token.encode(), submitted_token.encode()
    ):
        abort(400, "Invalid form token. Reload the page and try again.")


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
        if not 1 <= len(username) <= 80 or not 3 <= len(email) <= 254 or "@" not in email:
            flash("Enter a username and a valid email address.")
        elif not 8 <= len(password) <= 256:
            flash("Use a password between 8 and 256 characters.")
        else:
            db = get_db()
            password_hash = generate_password_hash(password)
            with db:
                account = db.execute(
                    """INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)
                       ON CONFLICT DO NOTHING""",
                    (username, email, password_hash),
                )
            if account.rowcount == 1:
                session.clear()
                session["user_id"] = account.lastrowid
                return redirect(url_for("dashboard"), code=303)
            flash("That username or email is already in use.")
        return render_template("login.html", mode="signup"), 400
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        validate_csrf()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if account and len(password) <= 256 and check_password_hash(account["password_hash"], password):
            session.clear()
            session["user_id"] = account["id"]
            return redirect(url_for("dashboard"), code=303)
        flash("Incorrect username or password.")
        return render_template("login.html", mode="login"), 401
    return render_template("login.html", mode="login")


@app.route("/logout", methods=["POST"])
def logout():
    validate_csrf()
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
def user():
    if g.user is None:
        return redirect(url_for("login"))
    return render_template("user.html")


def render_dashboard(new_key=None):
    active_key = get_db().execute(
        """SELECT key_suffix, label, created_at FROM api_keys
           WHERE user_id = ? AND revoked_at IS NULL""",
        (g.user["id"],),
    ).fetchone()
    response = make_response(render_template(
        "dashboard.html", active_key=active_key, new_key=new_key,
        max_label_length=MAX_KEY_LABEL_LENGTH,
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/dashboard")
def dashboard():
    if g.user is None:
        return redirect(url_for("login"))
    return render_dashboard()


def create_api_key(user_id, label=""):
    """Rotate the user's active key and return the new secret for display."""
    api_key = "ak_" + secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    db = get_db()
    with db:
        db.execute(
            """UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP
               WHERE user_id = ? AND revoked_at IS NULL""",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, key_hash, key_suffix, label) VALUES (?, ?, ?, ?)",
            (user_id, key_hash, api_key[-8:], label),
        )
    return api_key


@app.route("/api-key/generate", methods=["POST"])
def generate_api_key():
    if g.user is None:
        return redirect(url_for("login"), code=303)
    validate_csrf()
    label = request.form.get("key_label", "").strip()
    if len(label) > MAX_KEY_LABEL_LENGTH:
        flash(f"Use {MAX_KEY_LABEL_LENGTH} characters or fewer for the key label.")
        return redirect(url_for("dashboard"), code=303)
    api_key = create_api_key(g.user["id"], label)
    session.pop("csrf_token", None)
    return render_dashboard(new_key=api_key)


if __name__ == "__main__":
    init_db()
    app.run()

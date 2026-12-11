from hashlib import sha256
import os
import secrets
import sqlite3

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE_PATH=os.environ.get("DATABASE_PATH")
    or os.path.join(os.path.dirname(__file__), "database.db"),
    SESSION_COOKIE_SAMESITE="Lax",
)


def init_db():
    with app.app_context():
        get_db().executescript("""
            BEGIN;
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                key_hash TEXT NOT NULL UNIQUE,
                last_four TEXT NOT NULL,
                label TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                revoked_at TEXT
            );
            CREATE INDEX IF NOT EXISTS api_keys_by_user ON api_keys (user_id);
            CREATE UNIQUE INDEX IF NOT EXISTS active_api_key_by_user
                ON api_keys (user_id) WHERE revoked_at IS NULL;
            COMMIT;
        """)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE_PATH"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.before_request
def validate_form_token():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, description="Invalid form token. Reload the form and try again.")


@app.template_global()
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        local_part, _, domain = email.partition("@")
        if not 1 <= len(username) <= 80:
            flash("Enter a username of up to 80 characters.")
        elif len(email) > 254 or not local_part or not domain or "@" in domain or any(
            character.isspace() for character in email
        ):
            flash("Enter a valid email address.")
        elif not 8 <= len(password) <= 256:
            flash("Enter a password between 8 and 256 characters.")
        else:
            db = get_db()
            try:
                with db:
                    result = db.execute(
                        "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password)),
                    )
            except sqlite3.IntegrityError:
                flash("That username or email is already in use.")
            else:
                return start_session(result.lastrowid)
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if account and len(password) <= 256 and check_password_hash(account["password_hash"], password):
            return start_session(account["id"])
        flash("Invalid username or password.")
    return render_template("login.html", mode="login")


def start_session(user_id):
    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("dashboard"), code=303)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
def user():
    return render_template("user.html")


@app.route("/dashboard")
def dashboard():
    user_id = session.get("user_id")
    if user_id is None:
        return redirect(url_for("login"))
    return render_dashboard(user_id)


def render_dashboard(user_id, *, new_key=None, error=None):
    active_key = get_db().execute(
        """SELECT last_four, label, created_at FROM api_keys
           WHERE user_id = ? AND revoked_at IS NULL""",
        (user_id,),
    ).fetchone()
    return (
        render_template("dashboard.html", active_key=active_key, new_key=new_key, error=error),
        400 if error else 200,
        {"Cache-Control": "no-store"},
    )


@app.route("/api-key/generate", methods=["POST"])
def generate_api_key():
    user_id = session.get("user_id")
    if user_id is None:
        return redirect(url_for("login"), code=303)

    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        return render_dashboard(user_id, error="Enter a key label of up to 100 characters.")

    api_key = "ak_" + secrets.token_urlsafe(32)
    key_hash = sha256(api_key.encode("ascii")).hexdigest()
    db = get_db()
    with db:
        db.execute(
            """UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP
               WHERE user_id = ? AND revoked_at IS NULL""",
            (user_id,),
        )
        db.execute(
            "INSERT INTO api_keys (user_id, key_hash, last_four, label) VALUES (?, ?, ?, ?)",
            (user_id, key_hash, api_key[-4:], label),
        )
    return render_dashboard(user_id, new_key=api_key)


init_db()

if __name__ == "__main__":
    app.run()

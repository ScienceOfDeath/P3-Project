from flask import Flask, abort, request, session, render_template, g, redirect, url_for, flash, make_response
from hashlib import sha256
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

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
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            key_hash TEXT NOT NULL UNIQUE,
            key_prefix TEXT NOT NULL,
            label TEXT NOT NULL CHECK (length(label) <= 100),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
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
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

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
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    return render_api_key_dashboard()


def render_api_key_dashboard(*, error=None, status=200):
    active_key = get_db().execute(
        "SELECT key_prefix, label, created_at FROM api_keys WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    if "api_key_csrf_token" not in session:
        session["api_key_csrf_token"] = secrets.token_urlsafe(32)
    response = make_response(render_template(
        "dashboard.html",
        active_key=active_key,
        csrf_token=session["api_key_csrf_token"],
        error=error,
    ), status)
    response.headers["Cache-Control"] = "no-store"
    return response


def create_api_key(user_id, label=""):
    api_key = "ak_" + secrets.token_urlsafe(32)
    key_hash = sha256(api_key.encode("ascii")).hexdigest()
    db = get_db()
    with db:
        db.execute("""
            INSERT INTO api_keys (user_id, key_hash, key_prefix, label)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (user_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                key_prefix = excluded.key_prefix,
                label = excluded.label,
                created_at = excluded.created_at
        """, (user_id, key_hash, api_key[:11], label))
    return api_key


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    csrf_token = session.get("api_key_csrf_token")
    submitted_token = request.form.get("csrf_token", "")
    if not csrf_token or not secrets.compare_digest(
        csrf_token.encode("utf-8"), submitted_token.encode("utf-8")
    ):
        abort(403)

    label = request.form.get("key_label", "").strip()
    if len(label) > 100 or "\x00" in label:
        return render_api_key_dashboard(
            error="Enter a label of up to 100 characters without null characters.", status=400
        )

    api_key = create_api_key(session["user_id"], label)
    response = make_response(render_template("dashboard.html", api_key=api_key))
    response.headers["Cache-Control"] = "no-store"
    return response

if __name__ == "__main__":
    init_db()
    app.run()

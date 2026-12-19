from flask import Flask, request, session, render_template, g, redirect, url_for, flash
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
    db.execute("PRAGMA foreign_keys = ON;")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            api_key TEXT UNIQUE NOT NULL,
            label TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            last_used_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_id_active
            ON api_keys (user_id, active);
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
        g.db.execute("PRAGMA foreign_keys = ON;")
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _connect_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON;")
    return db


def generate_api_key(user_id, label=None):
    init_db()
    db = _connect_db()
    try:
        api_key = "sk-" + secrets.token_urlsafe(32)
        while db.execute("SELECT 1 FROM api_keys WHERE api_key = ?", (api_key,)).fetchone():
            api_key = "sk-" + secrets.token_urlsafe(32)

        db.execute("UPDATE api_keys SET active = 0 WHERE user_id = ? AND active = 1", (user_id,))
        db.execute(
            "INSERT INTO api_keys (user_id, api_key, label, active) VALUES (?, ?, ?, 1)",
            (user_id, api_key, label),
        )
        db.commit()
        return api_key
    finally:
        db.close()


def create_api_key(user_id, label=None):
    return generate_api_key(user_id, label)


def get_active_api_key(user_id):
    db = _connect_db()
    try:
        return db.execute(
            """
            SELECT api_key, label, created_at
            FROM api_keys
            WHERE user_id = ? AND active = 1
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
    finally:
        db.close()


def validate_api_key(api_key):
    if not api_key or not isinstance(api_key, str):
        return None

    api_key = api_key.strip()
    if not api_key:
        return None

    db = _connect_db()
    try:
        row = db.execute(
            "SELECT * FROM api_keys WHERE api_key = ? AND active = 1",
            (api_key,),
        ).fetchone()
        if row:
            db.execute(
                "UPDATE api_keys SET last_used_at = datetime('now') WHERE id = ?",
                (row["id"],),
            )
            db.commit()
        return row
    finally:
        db.close()


def _dashboard_context(user_id):
    row = get_active_api_key(user_id)
    return {
        "api_key": row["api_key"] if row else None,
        "api_key_label": row["label"] if row else None,
        "api_key_created_at": row["created_at"] if row else None,
    }


init_db()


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

    return render_template("dashboard.html", **_dashboard_context(session["user_id"]))


@app.route("/api-key/generate", methods=["POST"], endpoint="generate_api_key")
@login_required
def generate_api_key_route():

    label = request.form.get("key_label", "").strip() or None
    try:
        generate_api_key(session["user_id"], label)
        flash("New API key generated.")
    except sqlite3.Error:
        flash("Could not generate API key.")

    return render_template("dashboard.html", **_dashboard_context(session["user_id"]))

if __name__ == "__main__":
    init_db()
    app.run()

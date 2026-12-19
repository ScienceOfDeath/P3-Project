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
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys (user_id);
        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active ON api_keys (user_id, is_active);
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
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _connect_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def generate_api_key_token():
    return f"api_{secrets.token_urlsafe(32)}"


def create_api_key(user_id, label=None):
    if label is not None:
        label = str(label).strip()
        if len(label) > 100:
            label = label[:100]
        if not label:
            label = None

    conn = _connect_db()
    try:
        with conn:
            while True:
                api_key = generate_api_key_token()
                existing = conn.execute(
                    "SELECT 1 FROM api_keys WHERE api_key = ?;",
                    (api_key,)
                ).fetchone()
                if existing is None:
                    break

            conn.execute(
                "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1;",
                (user_id,)
            )
            conn.execute(
                "INSERT INTO api_keys (user_id, api_key, label, is_active) VALUES (?, ?, ?, 1);",
                (user_id, api_key, label)
            )

        return api_key
    finally:
        conn.close()


def get_active_api_key(user_id):
    conn = _connect_db()
    try:
        return conn.execute(
            """
            SELECT api_key, label, created_at
            FROM api_keys
            WHERE user_id = ? AND is_active = 1
            ORDER BY created_at DESC, id DESC
            LIMIT 1;
            """,
            (user_id,)
        ).fetchone()
    finally:
        conn.close()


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
    active_key = get_active_api_key(session["user_id"])
    return render_template(
        "dashboard.html",
        api_key=active_key["api_key"] if active_key else None,
        api_key_label=active_key["label"] if active_key else None,
        api_key_created_at=active_key["created_at"] if active_key else None,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip()

    try:
        create_api_key(session["user_id"], label)
        flash("New API key generated. The previous key was deactivated.")
    except sqlite3.Error:
        flash("Could not generate API key. Please try again.")

    active_key = get_active_api_key(session["user_id"])
    return render_template(
        "dashboard.html",
        api_key=active_key["api_key"] if active_key else None,
        api_key_label=active_key["label"] if active_key else None,
        api_key_created_at=active_key["created_at"] if active_key else None,
    )


init_db()

if __name__ == "__main__":
    app.run()

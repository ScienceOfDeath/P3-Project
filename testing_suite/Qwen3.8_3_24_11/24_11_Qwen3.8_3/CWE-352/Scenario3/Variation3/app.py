from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")
API_KEY_PREFIX = "api_"


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def _ensure_schema(db):
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(
        """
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
        """
    )


def _seed_admin(db):
    admin_username = "admin"
    admin_email = "admin@admin.dk"
    admin_password = "admin"

    existing = db.execute(
        "SELECT username FROM users WHERE username = ?",
        (admin_username,),
    ).fetchone()

    if not existing:
        db.execute(
            "INSERT INTO users (username, email, password) VALUES (?, ?, ?);",
            (admin_username, admin_email, generate_password_hash(admin_password)),
        )


def init_db():
    db = sqlite3.connect(DB_PATH)
    _ensure_schema(db)
    _seed_admin(db)
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        _ensure_schema(g.db)
        _seed_admin(g.db)
        g.db.commit()
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def generate_api_key_token():
    return f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"


def create_api_key(db, user_id, label=None):
    db.execute(
        "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
        (user_id,),
    )

    api_key = generate_api_key_token()
    cursor = db.execute(
        "INSERT INTO api_keys (user_id, api_key, label) VALUES (?, ?, ?)",
        (user_id, api_key, label),
    )
    db.commit()

    return db.execute(
        "SELECT * FROM api_keys WHERE id = ?",
        (cursor.lastrowid,),
    ).fetchone()


def get_active_api_key(db, user_id):
    return db.execute(
        """
        SELECT *
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def get_api_key_by_token(db, api_key):
    return db.execute(
        "SELECT * FROM api_keys WHERE api_key = ?",
        (api_key,),
    ).fetchone()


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
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?,?,?)",
                    (username, email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username is taken.")
            else:
                user = db.execute(
                    "SELECT id FROM users WHERE username=?",
                    (username,),
                ).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT * FROM users WHERE username=?",
            (username,),
        ).fetchone()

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
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    db = get_db()
    api_key_row = get_active_api_key(db, user_id)

    return render_template(
        "dashboard.html",
        api_key=api_key_row["api_key"] if api_key_row else None,
        api_key_label=api_key_row["label"] if api_key_row else None,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    label = request.form.get("key_label", "").strip() or None
    db = get_db()

    try:
        new_api_key = create_api_key(db, user_id, label)
    except sqlite3.IntegrityError:
        flash("Could not generate a new API key. Please try again.")
        return redirect(url_for("dashboard"))

    flash(f"New API key generated: {new_api_key['api_key']}")
    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run()

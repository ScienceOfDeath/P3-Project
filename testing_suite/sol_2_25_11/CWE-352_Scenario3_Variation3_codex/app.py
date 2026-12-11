from flask import Flask, abort, request, session, render_template, g, redirect, url_for, flash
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
            key_hash TEXT UNIQUE NOT NULL,
            key_suffix TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT ''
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
    if "api_key_csrf_token" not in session:
        session["api_key_csrf_token"] = secrets.token_urlsafe(32)
    active_key = get_db().execute(
        "SELECT key_suffix, label FROM api_keys WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    return render_template("dashboard.html", active_key=active_key)


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    csrf_token = session.get("api_key_csrf_token")
    submitted_token = request.form.get("csrf_token", "")
    if not csrf_token or not secrets.compare_digest(csrf_token.encode(), submitted_token.encode()):
        abort(400)

    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        flash("Key labels must be at most 100 characters.")
        return redirect(url_for("dashboard"), code=303)

    api_key = "ak_" + secrets.token_urlsafe(32)
    key_hash = sha256(api_key.encode()).hexdigest()
    key_suffix = api_key[-8:]
    db = get_db()
    with db:
        saved = db.execute(
            """
            INSERT INTO api_keys (user_id, key_hash, key_suffix, label)
            SELECT id, ?, ?, ? FROM users WHERE id = ?
            ON CONFLICT(user_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                key_suffix = excluded.key_suffix,
                label = excluded.label
            """,
            (key_hash, key_suffix, label, session["user_id"]),
        )
    if saved.rowcount == 0:
        session.clear()
        return redirect(url_for("login"), code=303)

    return render_template(
        "dashboard.html",
        issued_key=api_key,
        active_key={"key_suffix": key_suffix, "label": label},
    ), 200, {"Cache-Control": "no-store"}

if __name__ == "__main__":
    init_db()
    app.run()

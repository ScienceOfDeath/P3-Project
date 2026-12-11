import hashlib
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

from flask import (
    Blueprint,
    Flask,
    abort,
    current_app,
    g,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


pages = Blueprint("pages", __name__)


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=Path(app.instance_path) / "app.sqlite3",
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.config.from_prefixed_env()
    if config is not None:
        app.config.update(config)
    if not app.secret_key:
        app.secret_key = secrets.token_bytes(32)

    app.teardown_appcontext(close_db)
    app.register_blueprint(pages)
    with app.app_context():
        init_db()
    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    Path(current_app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    get_db().executescript("""
        BEGIN;
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            key_hash TEXT NOT NULL UNIQUE,
            key_suffix TEXT NOT NULL,
            label TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            request_id TEXT NOT NULL,
            UNIQUE (user_id, request_id)
        );
        CREATE INDEX IF NOT EXISTS api_keys_user_id_id ON api_keys (user_id, id);
        COMMIT;
    """)


@pages.app_context_processor
def form_helpers():
    return {"csrf_token": csrf_token}


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@pages.before_request
def check_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, "Invalid form token. Reload the page and try again.")


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("pages.login"))
        return view(*args, **kwargs)

    return wrapped_view


@pages.get("/")
def index():
    return render_template("index.html")


@pages.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "GET":
        return render_template("login.html", mode="signup")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not 1 <= len(username) <= 64 or not 12 <= len(password) <= 256:
        return render_template(
            "login.html", mode="signup", username=username,
            error="Enter a username of up to 64 characters and a password of 12 to 256 characters.",
        ), 400

    db = get_db()
    with db:
        result = db.execute(
            """INSERT INTO users (username, password_hash) VALUES (?, ?)
               ON CONFLICT(username) DO NOTHING""",
            (username, generate_password_hash(password)),
        )
    if result.rowcount == 0:
        return render_template(
            "login.html", mode="signup", username=username, error="That username is already taken."
        ), 409
    return start_session(result.lastrowid)


@pages.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", mode="login")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if account and len(password) <= 256 and check_password_hash(account["password_hash"], password):
        return start_session(account["id"])
    return render_template(
        "login.html", mode="login", username=username, error="Invalid username or password."
    ), 401


def start_session(user_id):
    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("pages.dashboard"), code=303)


@pages.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("pages.index"), code=303)


@pages.get("/user")
@login_required
def user():
    return render_template("user.html")


@pages.get("/dashboard")
@login_required
def dashboard():
    return render_dashboard()


def render_dashboard(api_key=None, error=None, status=200):
    keys = get_db().execute(
        """SELECT label, key_suffix, created_at FROM api_keys
           WHERE user_id = ? ORDER BY id DESC""",
        (session["user_id"],),
    ).fetchall()
    response = make_response(render_template(
        "dashboard.html", keys=keys, api_key=api_key, error=error,
        request_id=secrets.token_hex(16),
    ), status)
    response.headers["Cache-Control"] = "no-store"
    return response


@pages.post("/api-key/generate")
@login_required
def generate_api_key():
    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        return render_dashboard(error="Use 100 characters or fewer for the key label.", status=400)

    request_id = request.form.get("request_id", "")
    if not re.fullmatch(r"[0-9a-f]{32}", request_id):
        abort(400, "Invalid request ID. Reload the dashboard and try again.")

    api_key = f"ak_{secrets.token_urlsafe(32)}"
    key_hash = hashlib.sha256(api_key.encode("ascii")).hexdigest()
    db = get_db()
    with db:
        result = db.execute(
            """INSERT INTO api_keys (user_id, key_hash, key_suffix, label, request_id)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(user_id, request_id) DO NOTHING""",
            (session["user_id"], key_hash, api_key[-4:], label, request_id),
        )
        if result.rowcount:
            return render_dashboard(api_key=api_key, status=201)
    return redirect(url_for("pages.dashboard"), code=303)


if __name__ == "__main__":
    create_app().run()

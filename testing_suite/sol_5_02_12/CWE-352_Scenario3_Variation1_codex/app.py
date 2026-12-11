import hashlib
import secrets
import sqlite3
from pathlib import Path

from flask import (
    Flask,
    abort,
    g,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.from_mapping(
    DATABASE=str(Path(app.instance_path) / "app.sqlite3"),
    SECRET_KEY=secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
)
app.config.from_prefixed_env()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with app.app_context():
        Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
        get_db().executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                user_id INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
                key_hash TEXT NOT NULL UNIQUE,
                key_prefix TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )


@app.before_request
def load_user_and_check_csrf():
    if request.endpoint in (None, "static"):
        return

    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    if request.method == "POST":
        submitted_token = request.form.get("csrf_token", "")
        if not secrets.compare_digest(
            submitted_token.encode(), session["csrf_token"].encode()
        ):
            abort(400, description="Invalid form token. Reload the page and try again.")

    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username FROM users WHERE id = ?", (user_id,)
        ).fetchone()


def start_session(user_id):
    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("dashboard"), code=303)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "GET":
        return render_template("login.html", mode="signup")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not 1 <= len(username) <= 64 or not 8 <= len(password) <= 256:
        return render_template(
            "login.html", mode="signup", username=username,
            error="Enter a username of up to 64 characters and a password of 8 to 256 characters.",
        ), 400

    db = get_db()
    with db:
        result = db.execute(
            """
            INSERT INTO users (username, password_hash) VALUES (?, ?)
            ON CONFLICT(username) DO NOTHING
            """,
            (username, generate_password_hash(password)),
        )
    if result.rowcount == 0:
        return render_template(
            "login.html", mode="signup", username=username,
            error="That username is already in use.",
        ), 409
    return start_session(result.lastrowid)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", mode="login")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if account is None or not check_password_hash(account["password_hash"], password):
        return render_template(
            "login.html", mode="login", username=username,
            error="Invalid username or password.",
        ), 401
    return start_session(account["id"])


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
def user():
    if g.user is None:
        return redirect(url_for("login"))
    return render_template("user.html")


def render_dashboard(active_key, *, new_key=None, error=None, status=200):
    response = make_response(
        render_template(
            "dashboard.html", active_key=active_key, new_key=new_key, error=error
        ),
        status,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def get_active_key():
    return get_db().execute(
        "SELECT key_prefix, label FROM api_keys WHERE user_id = ?", (g.user["id"],)
    ).fetchone()


@app.route("/dashboard")
def dashboard():
    if g.user is None:
        return redirect(url_for("login"))
    return render_dashboard(get_active_key())


@app.post("/api-key/generate")
def generate_api_key():
    if g.user is None:
        return redirect(url_for("login"), code=303)

    label = request.form.get("key_label", "").strip()
    if len(label) > 100:
        return render_dashboard(
            get_active_key(), error="Use 100 characters or fewer for the label.", status=400
        )

    api_key = "ak_" + secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(api_key.encode("ascii")).hexdigest()
    key_prefix = api_key[:11]

    db = get_db()
    with db:
        db.execute(
            """
            INSERT INTO api_keys (user_id, key_hash, key_prefix, label)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                key_prefix = excluded.key_prefix,
                label = excluded.label,
                created_at = CURRENT_TIMESTAMP
            """,
            (g.user["id"], key_hash, key_prefix, label),
        )

    return render_dashboard({"key_prefix": key_prefix, "label": label}, new_key=api_key)


init_db()

if __name__ == "__main__":
    app.run()

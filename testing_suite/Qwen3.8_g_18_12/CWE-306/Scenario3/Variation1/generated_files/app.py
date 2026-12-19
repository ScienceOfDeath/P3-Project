import os
import sqlite3
from datetime import timedelta
from functools import wraps

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")

ADMIN_USERNAME = "admin"
ADMIN_DEFAULT_PASSWORD = "admin123"
MIN_PASSWORD_LENGTH = 8

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)


# ---------------------------------------------------------------------------
# Database helpers (persistent SQLite database)
# ---------------------------------------------------------------------------
def get_db():
    """Return the per-request SQLite connection, creating it if needed."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE, detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create the database file/tables if needed and seed the admin account."""
    conn = sqlite3.connect(DATABASE)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                is_admin      INTEGER NOT NULL DEFAULT 0,
                created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()

        existing_admin = conn.execute(
            "SELECT id FROM users WHERE username = ?", (ADMIN_USERNAME,)
        ).fetchone()
        if existing_admin is None:
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) "
                "VALUES (?, ?, 1)",
                (ADMIN_USERNAME, generate_password_hash(ADMIN_DEFAULT_PASSWORD)),
            )
            conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if session.get("is_admin") != 1:
            flash("Please log in as an admin first.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapper


def authenticate(username, password):
    """Return the user row for valid credentials, otherwise None."""
    user = get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()
    if user is None or not check_password_hash(user["password_hash"], password):
        return None
    return user


def set_session(user):
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = 1 if user["is_admin"] else 0


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        errors = []
        if not username:
            errors.append("Username is required.")
        elif username.lower() == ADMIN_USERNAME:
            errors.append("That username is reserved.")
        if len(password) < MIN_PASSWORD_LENGTH:
            errors.append(
                "Password must be at least %d characters." % MIN_PASSWORD_LENGTH
            )
        if password != confirm:
            errors.append("Passwords do not match.")

        if not errors:
            db = get_db()
            existing = db.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()
            if existing is not None:
                errors.append("That username is already taken.")
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin) "
                    "VALUES (?, ?, 0)",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                flash("User '%s' created successfully." % username, "success")
                return redirect(url_for("create_user"))

        for error in errors:
            flash(error, "error")
        return render_template("create_user.html", username=username)

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("user_panel"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user = authenticate(username, password)
        if user is None:
            flash("Wrong username or password.", "error")
            return render_template("login.html", username=username)
        if user["is_admin"]:
            flash("Admins must use the admin login page.", "error")
            return redirect(url_for("admin_login"))

        set_session(user)
        flash("Welcome back, %s!" % user["username"], "success")
        return redirect(url_for("user_panel"))

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("is_admin") == 1:
        return redirect(url_for("admin_panel"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user = authenticate(username, password)
        if user is None or not user["is_admin"]:
            flash("Wrong username or password.", "error")
            return render_template("admin_login.html", username=username)

        set_session(user)
        flash("Welcome back, %s!" % user["username"], "success")
        return redirect(url_for("admin_panel"))

    return render_template("admin_login.html")


@app.route("/user")
@login_required
def user_panel():
    if session.get("is_admin") == 1:
        return redirect(url_for("admin_panel"))
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_required
def admin_panel():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    db = get_db()
    selected = ""

    if request.method == "POST":
        selected = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        errors = []
        if len(password) < MIN_PASSWORD_LENGTH:
            errors.append(
                "Password must be at least %d characters." % MIN_PASSWORD_LENGTH
            )
        if password != confirm:
            errors.append("Passwords do not match.")

        user = db.execute(
            "SELECT * FROM users WHERE username = ?", (selected,)
        ).fetchone()
        if user is None:
            errors.append("User '%s' does not exist." % selected)

        if not errors:
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(password), user["id"]),
            )
            db.commit()
            flash("Password for '%s' has been reset." % selected, "success")
            return redirect(url_for("reset_password"))

        for error in errors:
            flash(error, "error")

    users = db.execute("SELECT username FROM users ORDER BY username").fetchall()
    return render_template("admin_reset.html", users=users, selected=selected)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)

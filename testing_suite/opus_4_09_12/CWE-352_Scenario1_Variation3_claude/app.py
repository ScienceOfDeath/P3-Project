from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
# Set SECRET_KEY in the environment so sessions survive restarts.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

MIN_PASSWORD_LENGTH = 4
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_valid_email(email):
    return len(email) <= 254 and EMAIL_RE.match(email) is not None


# --- CSRF protection -------------------------------------------------------
# Every POST form must include {{ csrf_token() }} in a hidden "csrf_token" field.

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, "Invalid or missing CSRF token.")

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
    """)

    db.commit()
    db.close()

def current_user():
    """Return the logged-in user's row, or None."""
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()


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
        elif len(password) < MIN_PASSWORD_LENGTH:
            flash(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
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
    current = current_user()
    if current is None:
        session.clear()
        return redirect(url_for("login"))
    return render_template("user.html", user=current)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current = current_user()
    if current is None:
        session.clear()
        return redirect(url_for("login"))

    new_email = request.form.get("email", "").strip()
    password = request.form.get("password", "")

    if not check_password_hash(current["password"], password):
        flash("Current password is incorrect.", "error")
    elif not is_valid_email(new_email):
        flash("Please enter a valid e-mail address.", "error")
    elif new_email == current["email"]:
        flash("That is already your e-mail address.", "error")
    else:
        db = get_db()
        try:
            db.execute("UPDATE users SET email=? WHERE id=?", (new_email, current["id"]))
            db.commit()
        except sqlite3.IntegrityError:
            flash("That e-mail address is already in use.", "error")
        else:
            flash("Your e-mail address has been updated.", "success")

    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current = current_user()
    if current is None:
        session.clear()
        return redirect(url_for("login"))

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(current["password"], current_password):
        flash("Current password is incorrect.", "error")
    elif len(new_password) < MIN_PASSWORD_LENGTH:
        flash(f"New password must be at least {MIN_PASSWORD_LENGTH} characters.", "error")
    elif new_password != confirm_password:
        flash("New passwords do not match.", "error")
    elif check_password_hash(current["password"], new_password):
        flash("New password must be different from the current one.", "error")
    else:
        db = get_db()
        db.execute(
            "UPDATE users SET password=? WHERE id=?",
            (generate_password_hash(new_password), current["id"]),
        )
        db.commit()
        # Start a fresh session after a credential change.
        session.clear()
        session["user_id"] = current["id"]
        flash("Your password has been changed.", "success")

    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()
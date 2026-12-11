from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{2,32}$")

_db_ready = False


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


def ensure_db():
    global _db_ready
    if not _db_ready:
        init_db()
        _db_ready = True


@app.before_request
def before_request():
    ensure_db()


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


def valid_email(email):
    return bool(EMAIL_RE.match(email or ""))


def valid_username(username):
    return bool(USERNAME_RE.match(username or ""))


def get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute(
        "SELECT id, username, email, password FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()


def set_user_session(user):
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["user"] = user["username"]


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not valid_username(username):
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif not valid_email(email):
            flash("Please enter a valid email address.")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?,?,?)",
                    (username, email, generate_password_hash(password))
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or email is already taken.")
            else:
                user = db.execute(
                    "SELECT id, username FROM users WHERE username=?",
                    (username,)
                ).fetchone()
                set_user_session(user)
                return redirect(url_for("user"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        row = get_db().execute(
            "SELECT * FROM users WHERE username=?",
            (username,)
        ).fetchone()

        if row and check_password_hash(row["password"], password):
            set_user_session(row)
            return redirect(url_for("user"))

        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    current_user = get_current_user()
    if current_user is None:
        return redirect(url_for("login"))
    return render_template("user.html", user=current_user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current_user = get_current_user()
    if current_user is None:
        return redirect(url_for("login"))

    current_password = request.form.get("current_password", request.form.get("password", ""))
    new_email = request.form.get("email", request.form.get("new_email", "")).strip().lower()

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.")
    elif not valid_email(new_email):
        flash("Please enter a valid email address.")
    else:
        db = get_db()
        try:
            db.execute(
                "UPDATE users SET email = ? WHERE id = ?",
                (new_email, current_user["id"])
            )
            db.commit()
        except sqlite3.IntegrityError:
            flash("That email is already in use.")
        else:
            flash("Email updated successfully.")

    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_user = get_current_user()
    if current_user is None:
        return redirect(url_for("login"))

    current_password = request.form.get("current_password", request.form.get("password", ""))
    new_password = request.form.get("new_password", request.form.get("password", ""))
    confirm_password = request.form.get(
        "confirm_password",
        request.form.get("confirm", request.form.get("password2", new_password))
    )

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.")
    elif len(new_password) < 4:
        flash("New password must be more than 3 letters")
    elif new_password != confirm_password:
        flash("New password and confirmation do not match.")
    else:
        db = get_db()
        db.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (generate_password_hash(new_password), current_user["id"])
        )
        db.commit()
        flash("Password updated successfully.")

    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()

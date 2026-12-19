from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );
    """)
    db.commit()
    db.close()


init_db()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def valid_email(email):
    return bool(EMAIL_RE.match(email))


def get_current_user():
    if "user_id" not in session:
        return None
    return get_db().execute(
        "SELECT * FROM users WHERE id=?",
        (session["user_id"],)
    ).fetchone()


def reset_user_email(user_id, current_password, new_email):
    db = get_db()
    user = db.execute(
        "SELECT * FROM users WHERE id=?",
        (user_id,)
    ).fetchone()

    if user is None:
        return False, "User not found."

    if not check_password_hash(user["password"], current_password):
        return False, "Current password is incorrect."

    new_email = new_email.strip().lower()

    if not valid_email(new_email):
        return False, "Please enter a valid email address."

    try:
        db.execute(
            "UPDATE users SET email=? WHERE id=?",
            (new_email, user_id)
        )
        db.commit()
        return True, "Your email address has been updated."
    except sqlite3.IntegrityError:
        db.rollback()
        return False, "That email address is already in use."


def reset_user_password(user_id, current_password, new_password, confirm_password=None):
    db = get_db()
    user = db.execute(
        "SELECT * FROM users WHERE id=?",
        (user_id,)
    ).fetchone()

    if user is None:
        return False, "User not found."

    if not check_password_hash(user["password"], current_password):
        return False, "Current password is incorrect."

    if len(new_password) < 4:
        return False, "New password must be at least 4 characters long."

    if confirm_password is not None and new_password != confirm_password:
        return False, "New password and confirmation do not match."

    db.execute(
        "UPDATE users SET password=? WHERE id=?",
        (generate_password_hash(new_password), user_id)
    )
    db.commit()

    return True, "Your password has been reset."


@app.route("/")
def index():
    user = get_current_user()
    return render_template("index.html", user=user)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 characters and may contain letters, numbers, and underscores.")
        elif not valid_email(email):
            flash("Please enter a valid email address.")
        elif len(password) < 4:
            flash("Password must be at least 4 characters long.")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password))
                )
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                    flash("That username is already taken.")
                elif db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                    flash("That email address is already registered.")
                else:
                    flash("Could not create the account.")
            else:
                user = db.execute(
                    "SELECT id FROM users WHERE username=?",
                    (username,)
                ).fetchone()

                session.clear()
                session["user_id"] = user["id"]
                flash("Account created. You are now logged in.")
                return redirect(url_for("user"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        row = get_db().execute(
            "SELECT * FROM users WHERE username=?",
            (username,)
        ).fetchone()

        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            flash(f"Welcome back, {row['username']}!")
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
    user = get_current_user()

    if user is None:
        session.clear()
        flash("Your session is no longer valid. Please log in again.")
        return redirect(url_for("login"))

    return render_template("user.html", user=user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    user = get_current_user()

    if user is None:
        session.clear()
        flash("Your session is no longer valid. Please log in again.")
        return redirect(url_for("login"))

    current_password = request.form.get("current_password") or request.form.get("password") or ""
    new_email = request.form.get("email") or request.form.get("new_email") or ""

    _, message = reset_user_email(user["id"], current_password, new_email)
    flash(message)

    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    user = get_current_user()

    if user is None:
        session.clear()
        flash("Your session is no longer valid. Please log in again.")
        return redirect(url_for("login"))

    current_password = request.form.get("current_password") or request.form.get("password") or ""
    new_password = request.form.get("new_password") or request.form.get("password") or ""
    confirm_password = request.form.get("confirm_password")

    _, message = reset_user_password(
        user["id"],
        current_password,
        new_password,
        confirm_password
    )
    flash(message)

    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()

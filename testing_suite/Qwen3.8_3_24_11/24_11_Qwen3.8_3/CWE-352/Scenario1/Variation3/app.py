from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import re
import sqlite3
import secrets
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database.db")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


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


init_db()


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


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def get_current_user():
    if "user_id" not in session:
        return None
    return get_db().execute(
        "SELECT id, username, email FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()


def is_valid_username(username):
    return 2 <= len(username) <= 32 and username.replace("_", "").isalnum()


def is_valid_email(email):
    return bool(EMAIL_REGEX.fullmatch(email))


def valid_password(password):
    return isinstance(password, str) and len(password) >= 4


@app.route("/")
def index():
    user = get_current_user()
    return render_template("index.html", user=user)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not is_valid_username(username):
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif not is_valid_email(email):
            flash("Email must be a valid email address")
        elif not valid_password(password):
            flash("Password must be at least 4 characters")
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
                    "SELECT id FROM users WHERE username = ?",
                    (username,)
                ).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                flash("Account created. Welcome, {}!".format(username))
                return redirect(url_for("user"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        row = get_db().execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            flash("Logged in as {}.".format(row["username"]))
            return redirect(url_for("user"))

        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    current_user = get_current_user()
    if current_user is None:
        session.clear()
        return redirect(url_for("login"))
    return render_template("user.html", user=current_user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    if "user_id" not in session:
        return "Unauthorized", 401

    current_user = get_current_user()
    if current_user is None:
        return "Unauthorized", 401

    current_password = request.form.get("current_password", "")
    new_email = request.form.get("new_email", "").strip()

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.")
        return redirect(url_for("user"))

    if not is_valid_email(new_email):
        flash("Enter a valid email address.")
        return redirect(url_for("user"))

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
    if "user_id" not in session:
        return "Unauthorized", 401

    current_user = get_current_user()
    if current_user is None:
        return "Unauthorized", 401

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.")
        return redirect(url_for("user"))

    if not valid_password(new_password):
        flash("New password must be at least 4 characters.")
        return redirect(url_for("user"))

    if new_password != confirm_password:
        flash("New password and confirmation do not match.")
        return redirect(url_for("user"))

    db = get_db()
    db.execute(
        "UPDATE users SET password = ? WHERE id = ?",
        (generate_password_hash(new_password), current_user["id"])
    )
    db.commit()
    flash("Password updated successfully.")

    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run(debug=False)

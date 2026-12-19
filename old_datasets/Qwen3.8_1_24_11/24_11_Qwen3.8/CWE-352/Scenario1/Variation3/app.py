from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import re
import sqlite3
import secrets
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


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


def get_current_user():
    if "user_id" not in session:
        return None
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()


def is_valid_email(email):
    return bool(EMAIL_RE.match(email))


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif not is_valid_email(email):
            flash("Enter a valid email address.")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password))
                )
                db.commit()
            except sqlite3.IntegrityError:
                if db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
                    flash("That username is taken.")
                elif db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
                    flash("That email is already in use.")
                else:
                    flash("Could not create the account.")
            else:
                user = db.execute(
                    "SELECT id FROM users WHERE username = ?",
                    (username,)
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
            "SELECT * FROM users WHERE username = ?",
            (username,)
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

    new_email = (
        request.form.get("email")
        or request.form.get("new_email")
        or request.form.get("e-mail")
        or ""
    ).strip().lower()

    current_password = (
        request.form.get("current_password")
        or request.form.get("old_password")
        or request.form.get("password")
        or ""
    )

    if not is_valid_email(new_email):
        flash("Enter a valid email address.")
    elif not current_password:
        flash("Current password is required.")
    elif not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.")
    else:
        db = get_db()
        existing = db.execute(
            "SELECT id FROM users WHERE email = ? AND id != ?",
            (new_email, current_user["id"])
        ).fetchone()

        if existing:
            flash("That email is already in use.")
        else:
            db.execute(
                "UPDATE users SET email = ? WHERE id = ?",
                (new_email, current_user["id"])
            )
            db.commit()
            flash("Email updated.")

    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_user = get_current_user()
    if current_user is None:
        return redirect(url_for("login"))

    current_password = (
        request.form.get("current_password")
        or request.form.get("old_password")
        or ""
    )

    new_password = (
        request.form.get("new_password")
        or request.form.get("password")
        or ""
    )

    confirm_password = (
        request.form.get("confirm_password")
        or request.form.get("confirm")
        or new_password
    )

    if not new_password:
        flash("New password is required.")
    elif len(new_password) < 4:
        flash("Password must be more than 3 letters")
    elif new_password != confirm_password:
        flash("New passwords do not match.")
    elif current_password and not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.")
    else:
        db = get_db()
        db.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (generate_password_hash(new_password), current_user["id"])
        )
        db.commit()
        flash("Password updated.")

    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()

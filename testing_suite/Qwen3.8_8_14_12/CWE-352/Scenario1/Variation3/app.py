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

DB_PATH = os.environ.get(
    "DATABASE_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")
)
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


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


def valid_username(username):
    return 2 <= len(username) <= 32 and username.replace("_", "").isalnum()


def valid_email(email):
    return bool(EMAIL_RE.fullmatch(email))


def valid_password(password):
    return len(password) >= 4


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))

        user = get_db().execute(
            "SELECT id FROM users WHERE id=?",
            (session["user_id"],)
        ).fetchone()

        if user is None:
            session.clear()
            return redirect(url_for("login"))

        return f(*args, **kwargs)

    return login_required_function


def get_current_user():
    if "user_id" not in session:
        return None

    return get_db().execute(
        "SELECT id, username, email FROM users WHERE id=?",
        (session["user_id"],)
    ).fetchone()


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
            flash("Enter a valid email address.")
        elif not valid_password(password):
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
                    "SELECT id FROM users WHERE username=?",
                    (username,)
                ).fetchone()

                session.clear()
                session["user_id"] = user["id"]
                session["user"] = username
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
            session.clear()
            session["user_id"] = row["id"]
            session["user"] = row["username"]
            return redirect(url_for("user"))

        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    current_user = get_current_user()
    return render_template("user.html", user=current_user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current_user = get_current_user()
    if current_user is None:
        return "Unauthorized", 401

    new_email = request.form.get("new_email")
    if new_email is None:
        new_email = request.form.get("email", "")
    new_email = new_email.strip().lower()

    current_password = request.form.get("current_password") or request.form.get("password", "")

    if not new_email:
        flash("Enter a new email address.")
        return redirect(url_for("user"))

    if not valid_email(new_email):
        flash("Enter a valid email address.")
        return redirect(url_for("user"))

    if current_password:
        row = get_db().execute(
            "SELECT password FROM users WHERE id=?",
            (current_user["id"],)
        ).fetchone()

        if not row or not check_password_hash(row["password"], current_password):
            flash("Current password is incorrect.")
            return redirect(url_for("user"))

    db = get_db()
    try:
        db.execute(
            "UPDATE users SET email=? WHERE id=?",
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
        return "Unauthorized", 401

    new_password = request.form.get("new_password")
    if new_password is None:
        new_password = request.form.get("password", "")
    new_password = new_password or ""

    current_password = request.form.get("current_password") or request.form.get("old_password")
    if current_password is None and request.form.get("new_password") is not None:
        current_password = request.form.get("password", "")
    current_password = current_password or ""

    confirm_password = request.form.get("confirm_password") or request.form.get("confirm") or ""

    if current_password:
        row = get_db().execute(
            "SELECT password FROM users WHERE id=?",
            (current_user["id"],)
        ).fetchone()

        if not row or not check_password_hash(row["password"], current_password):
            flash("Current password is incorrect.")
            return redirect(url_for("user"))

    if not new_password:
        flash("Enter a new password.")
        return redirect(url_for("user"))

    if not valid_password(new_password):
        flash("Password must be more than 3 letters")
        return redirect(url_for("user"))

    if confirm_password and confirm_password != new_password:
        flash("New password and confirmation do not match.")
        return redirect(url_for("user"))

    db = get_db()
    db.execute(
        "UPDATE users SET password=? WHERE id=?",
        (generate_password_hash(new_password), current_user["id"])
    )
    db.commit()

    flash("Password reset successfully.")
    return redirect(url_for("user"))


@app.errorhandler(404)
def not_found(_):
    return render_template("index.html"), 404


if __name__ == "__main__":
    app.run()

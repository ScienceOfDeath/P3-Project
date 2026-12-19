from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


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
        g.db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL
            );
        """)
        g.db.commit()
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def is_valid_email(email):
    return bool(EMAIL_PATTERN.match(email))


def get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def verify_current_password(user, password):
    return user is not None and check_password_hash(user["password"], password)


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
            flash("Enter a valid email address")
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
    return render_template("user.html", user=get_current_user())


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    user = get_current_user()
    if user is None:
        return "Unauthorized", 401

    current_password = request.form.get("current_password", "")
    new_email = request.form.get("new_email", "").strip().lower()

    if not verify_current_password(user, current_password):
        flash("Current password is incorrect.")
    elif not is_valid_email(new_email):
        flash("Enter a valid email address.")
    else:
        db = get_db()
        try:
            db.execute("UPDATE users SET email = ? WHERE id = ?", (new_email, user["id"]))
            db.commit()
            flash("Email updated successfully.")
            return redirect(url_for("user"))
        except sqlite3.IntegrityError:
            flash("That email is already in use.")

    return render_template("user.html", user=user)


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    user = get_current_user()
    if user is None:
        return "Unauthorized", 401

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not verify_current_password(user, current_password):
        flash("Current password is incorrect.")
    elif len(new_password) < 4:
        flash("New password must be more than 3 characters.")
    elif new_password != confirm_password:
        flash("New passwords do not match.")
    else:
        db = get_db()
        db.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (generate_password_hash(new_password), user["id"])
        )
        db.commit()
        flash("Password updated successfully.")
        return redirect(url_for("user"))

    return render_template("user.html", user=user)


if __name__ == "__main__":
    init_db()
    app.run()

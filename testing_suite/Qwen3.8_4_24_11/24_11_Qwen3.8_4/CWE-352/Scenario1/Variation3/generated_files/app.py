from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
import re
import secrets
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def is_valid_email(email):
    return bool(email) and bool(EMAIL_RE.match(email))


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
            flash("Password must be more than 3 characters.")
        else:
            db = get_db()
            existing_username = db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone()
            existing_email = db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone()

            if existing_username:
                flash("That username is taken.")
            elif existing_email:
                flash("That email is already in use.")
            else:
                try:
                    db.execute(
                        "INSERT INTO users (username, email, password) VALUES (?,?,?)",
                        (username, email, generate_password_hash(password))
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    flash("That username or email is already in use.")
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
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    row = get_db().execute(
        "SELECT id, username, email FROM users WHERE id=?",
        (session["user_id"],)
    ).fetchone()

    if row is None:
        session.clear()
        return redirect(url_for("login"))

    return render_template("user.html", user=row)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    if "user_id" not in session:
        return "Unauthorized", 401

    email = (
        request.form.get("email")
        or request.form.get("new_email")
        or request.form.get("password")
        or ""
    ).strip().lower()

    if not is_valid_email(email):
        flash("Enter a valid email address.")
    else:
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()

        if row is None:
            session.clear()
            return redirect(url_for("login"))

        if row["email"].lower() == email:
            flash("Email is already set to this address.")
        else:
            try:
                db.execute("UPDATE users SET email=? WHERE id=?", (email, row["id"]))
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

    current_password = request.form.get("current_password")
    new_password = (
        request.form.get("new_password")
        or request.form.get("password")
        or ""
    )
    confirm_password = request.form.get("confirm_password")

    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()

    if row is None:
        session.clear()
        return redirect(url_for("login"))

    if current_password is not None and not check_password_hash(row["password"], current_password):
        flash("Current password is incorrect.")
    elif len(new_password) < 4:
        flash("New password must be more than 3 characters.")
    elif confirm_password is not None and new_password != confirm_password:
        flash("New passwords do not match.")
    elif current_password is not None and new_password == current_password:
        flash("New password must be different from the current password.")
    else:
        db.execute(
            "UPDATE users SET password=? WHERE id=?",
            (generate_password_hash(new_password), row["id"])
        )
        db.commit()
        flash("Password updated successfully.")

    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()

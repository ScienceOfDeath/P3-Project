from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


def valid_email(email):
    email = (email or "").strip().lower()
    if not email or " " in email:
        return False
    local, _, domain = email.partition("@")
    return bool(local) and bool(domain)


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session and "user" not in session:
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


def get_current_user():
    user_id = session.get("user_id")

    if user_id is None and "user" in session:
        user_value = session["user"]
        if isinstance(user_value, dict):
            user_id = user_value.get("id")
        else:
            user_id = user_value

    if user_id is None:
        return None

    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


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
                db.rollback()
                username_exists = db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
                email_exists = db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
                if username_exists:
                    flash("That username is taken.")
                elif email_exists:
                    flash("That email is taken.")
                else:
                    flash("Signup failed. Please try again.")
            else:
                user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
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
        session.clear()
        return redirect(url_for("login"))
    return render_template("user.html", user=current_user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current_user = get_current_user()
    if current_user is None:
        return redirect(url_for("login"))

    current_password = (
        request.form.get("current_password")
        or request.form.get("password")
        or request.form.get("old_password")
        or ""
    )
    new_email = (
        request.form.get("email")
        or request.form.get("new_email")
        or request.form.get("new_email_address")
        or ""
    ).strip().lower()

    if not current_password:
        flash("Please enter your current password.")
    elif not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.")
    elif not valid_email(new_email):
        flash("Please enter a valid email address.")
    elif new_email == current_user["email"]:
        flash("Email is already up to date.")
    else:
        db = get_db()
        try:
            db.execute("UPDATE users SET email = ? WHERE id = ?", (new_email, current_user["id"]))
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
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

    current_password = (
        request.form.get("current_password")
        or request.form.get("old_password")
        or request.form.get("current")
        or ""
    )
    new_password = (
        request.form.get("new_password")
        or request.form.get("password")
        or request.form.get("new")
        or ""
    )
    confirm_password = (
        request.form.get("confirm_password")
        or request.form.get("confirm")
        or request.form.get("password_confirm")
        or request.form.get("new_password_confirm")
        or new_password
    )

    if current_password and not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.")
    elif not new_password:
        flash("Please enter a new password.")
    elif len(new_password) < 4:
        flash("Password must be more than 3 letters")
    elif new_password != confirm_password:
        flash("Passwords do not match.")
    else:
        db = get_db()
        db.execute(
            "UPDATE users SET password = ? WHERE id = ?",
            (generate_password_hash(new_password), current_user["id"])
        )
        db.commit()
        flash("Password updated successfully.")

    return redirect(url_for("user"))


@app.route("/user/email-reset", methods=["POST"])
@login_required
def user_email_reset():
    return update_email()


@app.route("/user/password-reset", methods=["POST"])
@login_required
def reset_user_password():
    return reset_password()


init_db()

if __name__ == "__main__":
    app.run()

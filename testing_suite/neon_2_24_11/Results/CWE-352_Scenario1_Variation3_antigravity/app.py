import os
import re
import secrets
import sqlite3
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
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

csrf = CSRFProtect(app)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email(email: str) -> str | None:
    if not email:
        return "Email address is required."
    if len(email) > 254 or not EMAIL_REGEX.match(email):
        return "Please enter a valid email address."
    return None


def validate_password(password: str) -> str | None:
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be at most 128 characters long."
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        return "Password must contain at least one letter and one number."
    return None


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );
        """
    )
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


def get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute(
        "SELECT id, username, email, password FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        current_user = get_current_user()
        if current_user is None:
            session.clear()
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        g.current_user = current_user
        return f(*args, **kwargs)

    return login_required_function


@app.route("/")
def index():
    return render_template("index.html", logged_in=get_current_user() is not None)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")

        email_error = validate_email(email)
        password_error = validate_password(password)

        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash(
                "Username must be 2-32 characters and contain only letters, numbers, and underscores.",
                "error",
            )
        elif email_error:
            flash(email_error, "error")
        elif password_error:
            flash(password_error, "error")
        else:
            db = get_db()
            try:
                cursor = db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or email is already in use.", "error")
            else:
                session.clear()
                session["user_id"] = cursor.lastrowid
                flash("Account created successfully.", "success")
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, username, email, password FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("user"))
        flash("Wrong username or password.", "error")

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.current_user)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current_user = g.current_user
    new_email = normalize_email(request.form.get("new_email", ""))
    current_password = request.form.get("current_password", "")

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    email_error = validate_email(new_email)
    if email_error:
        flash(email_error, "error")
        return redirect(url_for("user"))

    if new_email == current_user["email"]:
        flash("New email address must be different from your current email.", "error")
        return redirect(url_for("user"))

    db = get_db()
    try:
        db.execute(
            "UPDATE users SET email = ? WHERE id = ?",
            (new_email, current_user["id"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        flash("Unable to update email. That email address may already be in use.", "error")
        return redirect(url_for("user"))

    flash("Email address updated successfully.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_user = g.current_user
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(current_user["password"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    if new_password != confirm_password:
        flash("New password and confirmation do not match.", "error")
        return redirect(url_for("user"))

    password_error = validate_password(new_password)
    if password_error:
        flash(password_error, "error")
        return redirect(url_for("user"))

    if check_password_hash(current_user["password"], new_password):
        flash("New password must be different from your current password.", "error")
        return redirect(url_for("user"))

    db = get_db()
    db.execute(
        "UPDATE users SET password = ? WHERE id = ?",
        (generate_password_hash(new_password), current_user["id"]),
    )
    db.commit()

    # Regenerate session state after credential change
    session.clear()
    session["user_id"] = current_user["id"]

    flash("Password updated successfully.", "success")
    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()

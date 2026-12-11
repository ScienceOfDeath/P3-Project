import hmac
import os
import secrets
import sqlite3
from functools import wraps

from email_validator import EmailNotValidError, validate_email
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.from_mapping(
    SECRET_KEY=secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    DATABASE=os.path.join(os.path.dirname(__file__), "database.db"),
)
app.config.from_prefixed_env()

MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128
PASSWORD_LENGTH_MESSAGE = (
    f"Use a password between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters."
)


def init_db():
    db = get_db()
    db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    """)
    db.commit()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals.update(
    csrf_token=csrf_token,
    min_password_length=MIN_PASSWORD_LENGTH,
    max_password_length=MAX_PASSWORD_LENGTH,
)


@app.before_request
def protect_form_submissions():
    if request.method == "POST" and request.endpoint is not None:
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
            abort(400, "This form has expired or is invalid. Reload the page and try again.")


def password_session_key(password_hash):
    secret = app.secret_key
    if isinstance(secret, str):
        secret = secret.encode()
    return hmac.digest(secret, password_hash.encode(), "sha256").hex()


def start_session(user_id, password_hash):
    session.clear()
    session["user_id"] = user_id
    session["password_session_key"] = password_session_key(password_hash)


def login_required(view):
    @wraps(view)
    def protected_view(*args, **kwargs):
        user_id = session.get("user_id")
        if user_id is None:
            return redirect(url_for("login"))

        account = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        session_key = session.get("password_session_key", "")
        if account is None or not hmac.compare_digest(
            session_key, password_session_key(account["password"])
        ):
            session.clear()
            return redirect(url_for("login"))

        g.account = account
        return view(*args, **kwargs)

    return protected_view


def normalize_email(value):
    return validate_email(value.strip(), check_deliverability=False).normalized


def email_in_use(db, email, exclude_user_id=None):
    return db.execute(
        "SELECT 1 FROM users WHERE trim(email) = ? COLLATE NOCASE AND id IS NOT ? LIMIT 1",
        (email, exclude_user_id),
    ).fetchone() is not None


def valid_password_length(password):
    return MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Use 2–32 letters, numbers, or underscores for your username.")
        elif not valid_password_length(password):
            flash(PASSWORD_LENGTH_MESSAGE)
        else:
            try:
                email = normalize_email(request.form.get("email", ""))
            except EmailNotValidError:
                flash("Enter a valid email address.")
            else:
                db = get_db()
                password_hash = generate_password_hash(password)
                try:
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        if email_in_use(db, email):
                            flash("That email address is already in use.")
                            return render_template("login.html", mode="signup")
                        result = db.execute(
                            "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                            (username, email, password_hash),
                        )
                except sqlite3.IntegrityError:
                    flash("That username or email address is already in use.")
                else:
                    start_session(result.lastrowid, password_hash)
                    return redirect(url_for("user"))
    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = get_db().execute(
            "SELECT id, password FROM users WHERE username = ?", (username,)
        ).fetchone()
        if account and check_password_hash(account["password"], password):
            start_session(account["id"], account["password"])
            return redirect(url_for("user"))
        flash("Wrong username or password.")

    return render_template("login.html", mode="login")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
@login_required
def user():
    return render_template(
        "user.html", username=g.account["username"], email=g.account["email"]
    ), {"Cache-Control": "no-store"}


def profile_message(message):
    flash(message)
    return redirect(url_for("user"), code=303)


def current_password_matches():
    return check_password_hash(g.account["password"], request.form.get("current_password", ""))


@app.post("/user/update-email")
@login_required
def update_email():
    if not current_password_matches():
        return profile_message("The current password is incorrect.")

    try:
        email = normalize_email(request.form.get("email", ""))
    except EmailNotValidError:
        return profile_message("Enter a valid email address.")

    db = get_db()
    with db:
        # Serialize the duplicate check with signups and other address changes.
        db.execute("BEGIN IMMEDIATE")
        if email_in_use(db, email, exclude_user_id=g.account["id"]):
            return profile_message("That email address is already in use.")
        result = db.execute(
            "UPDATE users SET email = ? WHERE id = ? AND password = ?",
            (email, g.account["id"], g.account["password"]),
        )

    if result.rowcount != 1:
        return profile_message("Your account changed. Sign in again and retry.")
    return profile_message("Your email address was changed.")


@app.post("/user/reset-password")
@login_required
def reset_password():
    if not current_password_matches():
        return profile_message("The current password is incorrect.")

    password = request.form.get("new_password", "")
    if not valid_password_length(password):
        return profile_message(PASSWORD_LENGTH_MESSAGE)
    if password != request.form.get("confirm_password", ""):
        return profile_message("The new passwords do not match.")
    if password == request.form.get("current_password"):
        return profile_message("Choose a password different from your current password.")

    password_hash = generate_password_hash(password)
    db = get_db()
    with db:
        result = db.execute(
            "UPDATE users SET password = ? WHERE id = ? AND password = ?",
            (password_hash, g.account["id"], g.account["password"]),
        )

    if result.rowcount != 1:
        return profile_message("Your account changed. Sign in again and retry.")
    start_session(g.account["id"], password_hash)
    return profile_message("Your password was changed. Other sessions were signed out.")


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run()

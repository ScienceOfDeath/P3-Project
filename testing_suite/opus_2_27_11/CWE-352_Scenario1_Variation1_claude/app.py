import functools
import os
import re
import secrets
import sqlite3

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

import db

app = Flask(__name__)
os.makedirs(app.instance_path, exist_ok=True)

secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    # Dev fallback: sessions won't survive a restart. Set SECRET_KEY in production.
    secret_key = secrets.token_hex(32)
    app.logger.warning("SECRET_KEY not set; using a random key for this run.")

app.config.update(
    SECRET_KEY=secret_key,
    DATABASE=os.environ.get(
        "DATABASE", os.path.join(app.instance_path, "app.sqlite")
    ),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

db.init_app(app)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
# Used to keep login timing the same whether or not the email exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

def normalize_email(raw):
    return (raw or "").strip().lower()


def validate_email(email):
    if not email:
        return "E-mail is required."
    if len(email) > 254 or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_new_password(password, confirm):
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# --------------------------------------------------------------------------
# CSRF protection
# --------------------------------------------------------------------------

def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("_csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token.")


# --------------------------------------------------------------------------
# Session / authentication
# --------------------------------------------------------------------------

def login_user(user):
    # Clear first to prevent session fixation, then start a fresh session.
    session.clear()
    session["user_id"] = user["id"]
    session["auth_version"] = user["auth_version"]
    get_csrf_token()


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = db.get_db().execute(
        "SELECT id, email, auth_version FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if user is None or user["auth_version"] != session.get("auth_version"):
        # User deleted or password changed elsewhere: drop the stale session.
        session.pop("user_id", None)
        session.pop("auth_version", None)
        return
    g.user = user


def login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(**kwargs)

    return wrapped


def verify_current_password(user_id, password):
    row = db.get_db().execute(
        "SELECT password_hash FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    return row is not None and check_password_hash(row["password_hash"], password or "")


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("user"))
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_email(email) or validate_new_password(password, confirm)
        if error is None:
            conn = db.get_db()
            try:
                cur = conn.execute(
                    "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                    (email, generate_password_hash(password)),
                )
                conn.commit()
            except sqlite3.IntegrityError:
                error = "An account with that e-mail already exists."
            else:
                user = conn.execute(
                    "SELECT id, auth_version FROM users WHERE id = ?",
                    (cur.lastrowid,),
                ).fetchone()
                login_user(user)
                flash("Account created.", "success")
                return redirect(url_for("user"))
        flash(error, "error")
        return render_template("register.html", email=email), 400
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("user"))
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        user = db.get_db().execute(
            "SELECT id, password_hash, auth_version FROM users WHERE email = ?",
            (email,),
        ).fetchone()
        if user is None:
            check_password_hash(_DUMMY_HASH, password)  # equalize timing
        elif check_password_hash(user["password_hash"], password):
            login_user(user)
            return redirect(url_for("user"))
        flash("Invalid e-mail or password.", "error")
        return render_template("login.html", email=email), 401
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_mail():
    new_email = normalize_email(request.form.get("new_email"))
    current_password = request.form.get("current_password", "")

    if not verify_current_password(g.user["id"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_email(new_email)
    if error is None and new_email == g.user["email"].lower():
        error = "That is already your e-mail address."
    if error:
        flash(error, "error")
        return redirect(url_for("user"))

    conn = db.get_db()
    try:
        conn.execute(
            "UPDATE users SET email = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (new_email, g.user["id"]),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        flash("That e-mail address is already in use.", "error")
        return redirect(url_for("user"))

    flash("Your e-mail address has been updated.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")

    if not verify_current_password(g.user["id"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_new_password(new_password, confirm)
    if error is None and new_password == current_password:
        error = "New password must be different from the current one."
    if error:
        flash(error, "error")
        return redirect(url_for("user"))

    conn = db.get_db()
    conn.execute(
        "UPDATE users SET password_hash = ?, auth_version = auth_version + 1, "
        "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(new_password), g.user["id"]),
    )
    conn.commit()

    # Re-issue this session with the new auth_version; all other sessions are now invalid.
    user = conn.execute(
        "SELECT id, auth_version FROM users WHERE id = ?", (g.user["id"],)
    ).fetchone()
    login_user(user)
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()

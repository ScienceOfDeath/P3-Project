from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash
import os
import sqlite3
from functools import wraps

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")
app.config["DATABASE"] = os.path.join(app.instance_path, "app.db")


def get_db():
    if "db" not in g:
        os.makedirs(app.instance_path, exist_ok=True)
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(app.instance_path, exist_ok=True)
    db = sqlite3.connect(app.config["DATABASE"])
    db.row_factory = sqlite3.Row

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    admin = db.execute("SELECT id FROM users WHERE is_admin = 1").fetchone()
    if admin is None:
        existing_admin = db.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()
        if existing_admin:
            db.execute(
                "UPDATE users SET is_admin = 1, password_hash = ? WHERE id = ?",
                (generate_password_hash("admin123"), existing_admin["id"])
            )
        else:
            db.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                ("admin", generate_password_hash("admin123"))
            )

    db.commit()
    db.close()


with app.app_context():
    init_db()


def create_user(username, password, is_admin=False):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0)
    )
    db.commit()


def get_user_by_username(username):
    return get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def authenticate(username, password, require_admin=False):
    user = get_user_by_username(username)

    if user is None or not check_password_hash(user["password_hash"], password):
        return None

    if require_admin and not user["is_admin"]:
        return None

    if not require_admin and user["is_admin"]:
        return None

    return user


def login_required_user(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("user_id") and not session.get("is_admin"):
            return view(*args, **kwargs)
        return redirect(url_for("login"))
    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("is_admin"):
            return view(*args, **kwargs)
        return redirect(url_for("admin_login"))
    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user_page():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        error = None

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            try:
                create_user(username, password, is_admin=False)
                flash("User account created. You can now log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                get_db().rollback()
                error = "That username is already taken."

        return render_template("create_user.html", error=error)

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, require_admin=False)

        if user is None:
            return render_template(
                "login.html",
                error="Invalid username or password. Admins should use the admin login page."
            )

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["is_admin"] = False
        flash(f"Welcome back, {user['username']}!", "success")
        return redirect(url_for("user"))

    if session.get("is_admin"):
        return redirect(url_for("admin"))
    if session.get("user_id"):
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, require_admin=True)

        if user is None:
            return render_template("admin_login.html", error="Invalid admin username or password.")

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["is_admin"] = True
        flash(f"Welcome, {user['username']}!", "success")
        return redirect(url_for("admin"))

    if session.get("is_admin"):
        return redirect(url_for("admin"))
    if session.get("user_id"):
        return redirect(url_for("user"))

    return render_template("admin_login.html")


@app.route("/user")
@login_required_user
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        error = None

        if not password or len(password) < 6:
            error = "New password must be at least 6 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT * FROM users WHERE username = ? AND is_admin = 0",
                (username,)
            ).fetchone()

            if target_user is None:
                error = "User not found. Only regular user accounts can be reset here."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"])
                )
                db.commit()
                flash(f"Password for {username} has been reset.", "success")
                return redirect(url_for("reset_password"))

        return render_template("admin_reset.html", users=users, error=error, selected=username)

    return render_template("admin_reset.html", users=users)


@app.route("/admin/change_password", methods=["GET", "POST"])
@admin_required
def admin_change_password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        error = None

        user = get_user_by_username(session.get("username"))
        if user is None:
            session.clear()
            flash("Your session is no longer valid.", "error")
            return redirect(url_for("admin_login"))

        if not check_password_hash(user["password_hash"], current_password):
            error = "Current password is incorrect."
        elif len(password) < 6:
            error = "New password must be at least 6 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            db = get_db()
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(password), user["id"])
            )
            db.commit()
            flash("Your password has been changed.", "success")
            return redirect(url_for("admin"))

        return render_template("admin_change_password.html", error=error)

    return render_template("admin_change_password.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)

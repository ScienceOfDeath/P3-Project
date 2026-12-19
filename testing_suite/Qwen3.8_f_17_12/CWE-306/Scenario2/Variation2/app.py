import os
import sqlite3
from functools import wraps

from flask import (
    Flask,
    render_template,
    url_for,
    request,
    session,
    redirect,
    flash,
    g,
)
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin'))
        )
        """
    )

    admin_count = db.execute(
        "SELECT COUNT(*) AS count FROM users WHERE role = 'admin'"
    ).fetchone()[0]

    if admin_count == 0:
        admin_username = os.environ.get("ADMIN_USERNAME", "admin")
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")

        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (admin_username, generate_password_hash(admin_password), "admin"),
        )

    db.commit()
    db.close()


init_db()


def get_user(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login" if role == "user" else "admin_login"))

            if session.get("role") != role:
                return redirect(url_for("login" if role == "user" else "admin_login"))

            return view(*args, **kwargs)

        return wrapper

    return decorator


@app.route("/")
def index():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
            return render_template("create_user.html"), 400

        if len(password) < 8:
            flash("Password must be at least 8 characters.", "error")
            return render_template("create_user.html"), 400

        if get_user(username):
            flash("Username already exists.", "error")
            return render_template("create_user.html"), 400

        get_db().execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), "user"),
        )
        get_db().commit()

        flash("User created successfully.", "success")
        return redirect(url_for("create_user"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user(username)

        if (
            user
            and user["role"] == "user"
            and check_password_hash(user["password_hash"], password)
        ):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        flash("Wrong username or password.", "error")
        return render_template("login.html"), 401

    return render_template("login.html")


@app.route("/user")
@role_required("user")
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user(username)

        if (
            user
            and user["role"] == "admin"
            and check_password_hash(user["password_hash"], password)
        ):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

        flash("Wrong username or password.", "error")
        return render_template("admin_login.html"), 401

    return render_template("admin_login.html")


@app.route("/admin")
@role_required("admin")
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@role_required("admin")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
            return render_template("admin_reset.html"), 400

        if len(password) < 8:
            flash("Password must be at least 8 characters.", "error")
            return render_template("admin_reset.html"), 400

        user = get_db().execute(
            "SELECT * FROM users WHERE username = ? AND role = 'user'",
            (username,),
        ).fetchone()

        if not user:
            flash("User not found.", "error")
            return render_template("admin_reset.html"), 404

        get_db().execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), user["id"]),
        )
        get_db().commit()

        flash("Password reset successfully.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

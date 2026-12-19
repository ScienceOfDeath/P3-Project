from flask import Flask, render_template, url_for, request, session, redirect, g, flash
import hashlib
import os
import secrets
import sqlite3
import functools


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or "change-me-in-production"
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax"
)

DB_NAME = "app.db"
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME") or "admin"
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or "admin"


def get_db():
    if "db" not in g:
        os.makedirs(app.instance_path, exist_ok=True)
        g.db = sqlite3.connect(os.path.join(app.instance_path, DB_NAME))
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def hash_password(password):
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    )
    return f"{salt}${derived.hex()}"


def verify_password(password, password_hash):
    try:
        salt, stored_hash = password_hash.split("$", 1)
    except (ValueError, AttributeError):
        return False

    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    )
    return secrets.compare_digest(derived.hex(), stored_hash)


def init_db():
    os.makedirs(app.instance_path, exist_ok=True)
    db = sqlite3.connect(os.path.join(app.instance_path, DB_NAME))
    db.row_factory = sqlite3.Row

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user'
        )
        """
    )

    admin_exists = db.execute(
        "SELECT 1 FROM users WHERE username = ? AND role = ?",
        (ADMIN_USERNAME, "admin")
    ).fetchone()

    if admin_exists is None:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (ADMIN_USERNAME, hash_password(ADMIN_PASSWORD), "admin")
        )

    db.commit()
    db.close()


def login_required(role):
    def decorator(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            current_role = session.get("role")

            if "username" not in session or current_role != role:
                if current_role == "admin" and role == "user":
                    return redirect(url_for("admin"))
                if current_role == "user" and role == "admin":
                    return redirect(url_for("user"))
                if role == "admin":
                    return redirect(url_for("admin_login"))
                return redirect(url_for("login"))

            return view(*args, **kwargs)

        return wrapper

    return decorator


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "").strip()

        if not username or not password:
            flash("Username and password are required.", "error")
        elif password_confirm and password_confirm != password:
            flash("Passwords do not match.", "error")
        elif username.lower() in {"admin", ADMIN_USERNAME.lower()}:
            flash("That username is reserved.", "error")
        else:
            db = get_db()
            existing = db.execute(
                "SELECT 1 FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            if existing:
                flash("Username already exists.", "error")
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, hash_password(password), "user")
                )
                db.commit()
                flash("User created successfully. You can now log in.", "success")
                return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if user is None or user["role"] != "user" or not verify_password(password, user["password_hash"]):
            flash("Wrong username or password.", "error")
        else:
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if user is None or user["role"] != "admin" or not verify_password(password, user["password_hash"]):
            flash("Wrong username or password.", "error")
        else:
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
@login_required("user")
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@login_required("admin")
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@login_required("admin")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            if target_user is None:
                flash("User not found.", "error")
            elif target_user["role"] != "user":
                flash("Only regular user accounts can be reset from this panel.", "error")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (hash_password(password), target_user["id"])
                )
                db.commit()
                flash(f"Password for {username} has been reset.", "success")
                return redirect(url_for("reset_password"))

    users = get_db().execute(
        "SELECT username FROM users WHERE role = ? ORDER BY username",
        ("user",)
    ).fetchall()

    return render_template("admin_reset.html", users=users)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


init_db()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

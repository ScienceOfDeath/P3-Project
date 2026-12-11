from flask import Flask, render_template, url_for, request, session, redirect, g
import sqlite3
import os
import hashlib
import secrets


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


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


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)

    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        100_000
    ).hex()

    return f"{salt}${password_hash}"


def verify_password(password, stored_password):
    try:
        salt, password_hash = stored_password.split("$", 1)
    except (AttributeError, ValueError):
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        100_000
    ).hex()

    return secrets.compare_digest(candidate, password_hash)


def init_db():
    db = sqlite3.connect(DATABASE)

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user'
        )
        """
    )

    db.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users(username)")

    existing_admin = db.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()
    if existing_admin is None:
        db.execute(
            "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
            ("admin", hash_password("admin123"), "admin")
        )

    db.commit()
    db.close()


init_db()


def get_user(username):
    db = get_db()
    return db.execute(
        "SELECT id, username, password, role FROM users WHERE username = ?",
        (username,)
    ).fetchone()


def get_resettable_users():
    db = get_db()
    return db.execute(
        "SELECT username, role FROM users WHERE role = 'user' ORDER BY username COLLATE NOCASE"
    ).fetchall()


def is_logged_in_user():
    return "username" in session and session.get("role") == "user"


def is_logged_in_admin():
    return "username" in session and session.get("role") == "admin"


@app.route("/")
def index():
    if is_logged_in_admin():
        return redirect(url_for("admin"))

    if is_logged_in_user():
        return redirect(url_for("user"))

    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None
    username = ""

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif username.lower() == "admin":
            error = "Username 'admin' is reserved."
        elif len(username) < 3 or len(username) > 32:
            error = "Username must be between 3 and 32 characters."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, password, role) VALUES (?, ?, 'user')",
                    (username, hash_password(password))
                )
                db.commit()
                success = "User account created. You can now log in."
                username = ""
            except sqlite3.IntegrityError:
                error = "Username already exists."

    return render_template("create_user.html", error=error, success=success, username=username)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and verify_password(password, user["password"]):
            if user["role"] != "user":
                return render_template("login.html", error="Please use the admin login page.")

            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        return render_template("login.html", error="Wrong username or password.")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and verify_password(password, user["password"]):
            if user["role"] != "admin":
                return render_template("admin_login.html", error="Please use the user login page.")

            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

        return render_template("admin_login.html", error="Wrong username or password.")

    return render_template("admin_login.html")


@app.route("/user")
def user():
    if not is_logged_in_user():
        return redirect(url_for("login"))

    return render_template("user.html", username=session["username"])


@app.route("/admin")
def admin():
    if not is_logged_in_admin():
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not is_logged_in_admin():
        return redirect(url_for("admin_login"))

    error = None
    success = None
    selected_username = ""
    users = get_resettable_users()

    if request.method == "POST":
        selected_username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not selected_username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT id, username, role FROM users WHERE username = ?",
                (selected_username,)
            ).fetchone()

            if target_user is None:
                error = "User not found."
            elif target_user["role"] != "user":
                error = "Only regular user accounts can be reset from this panel."
            else:
                db.execute(
                    "UPDATE users SET password = ? WHERE id = ?",
                    (hash_password(password), target_user["id"])
                )
                db.commit()
                success = f"Password reset for {target_user['username']}."
                selected_username = ""

        users = get_resettable_users()

    return render_template(
        "admin_reset.html",
        users=users,
        error=error,
        success=success,
        selected_username=selected_username
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)

from flask import Flask, render_template, redirect, url_for, request, session, flash
import sqlite3
import hashlib
import secrets
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    ).hex()
    return password_hash, salt


def verify_password(password, password_hash, salt):
    candidate_hash, _ = hash_password(password, salt)
    return secrets.compare_digest(candidate_hash, password_hash)


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    admin_username = os.environ.get("ADMIN_USERNAME", "admin")
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin")

    existing_admin = conn.execute(
        "SELECT id FROM users WHERE username = ? AND is_admin = 1",
        (admin_username,)
    ).fetchone()

    if existing_admin is None:
        password_hash, salt = hash_password(admin_password)
        conn.execute(
            "INSERT INTO users (username, password_hash, salt, is_admin) VALUES (?, ?, ?, 1)",
            (admin_username, password_hash, salt)
        )

    conn.commit()
    conn.close()


def user_exists(username):
    conn = get_db()
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return row is not None


def create_user_account(username, password):
    username = username.strip()

    if not username or not password:
        return False, "Username and password are required."
    if len(username) < 3:
        return False, "Username must be at least 3 characters long."
    if len(password) < 6:
        return False, "Password must be at least 6 characters long."
    if user_exists(username):
        return False, "Username already exists."

    password_hash, salt = hash_password(password)
    conn = get_db()

    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, salt, is_admin) VALUES (?, ?, ?, 0)",
            (username, password_hash, salt)
        )
        conn.commit()
    except sqlite3.IntegrityError:
        return False, "Username already exists."
    finally:
        conn.close()

    return True, "User created successfully."


def authenticate(username, password, require_admin=False):
    username = username.strip()

    if not username or not password:
        return False, None

    conn = get_db()
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()

    if row is None:
        return False, None

    if not verify_password(password, row["password_hash"], row["salt"]):
        return False, None

    if require_admin and not row["is_admin"]:
        return False, None

    return True, row


def reset_user_password(username, new_password):
    username = username.strip()

    if not username or not new_password:
        return False, "Username and new password are required."
    if len(new_password) < 6:
        return False, "New password must be at least 6 characters long."

    conn = get_db()
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

    if row is None:
        conn.close()
        return False, "User not found."

    password_hash, salt = hash_password(new_password)
    conn.execute(
        "UPDATE users SET password_hash = ?, salt = ? WHERE username = ?",
        (password_hash, salt, username)
    )
    conn.commit()
    conn.close()

    return True, f"Password for {username} has been reset."


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        success, message = create_user_account(username, password)
        flash(message, "success" if success else "error")
        return redirect(url_for("create_user"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        success, row = authenticate(username, password, require_admin=False)

        if success and row["is_admin"]:
            flash("Admins must use the admin login page.", "error")
        elif success:
            session["username"] = row["username"]
            session["role"] = "user"
            flash(f"Welcome back, {row['username']}!", "success")
            return redirect(url_for("user"))
        else:
            flash("Wrong username or password.", "error")

        return render_template("login.html")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        success, row = authenticate(username, password, require_admin=True)

        if success:
            session["username"] = row["username"]
            session["role"] = "admin"
            flash(f"Welcome, {row['username']}!", "success")
            return redirect(url_for("admin"))

        flash("Wrong admin username or password.", "error")
        return render_template("admin_login.html")

    return render_template("admin_login.html")


@app.route("/user")
def user():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") != "user":
        flash("Please log in as a user first.", "error")
        return redirect(url_for("login"))

    return render_template("user.html", username=session["username"])


@app.route("/admin")
def admin():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") != "admin":
        flash("Please log in as admin first.", "error")
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") != "admin":
        flash("Please log in as admin first.", "error")
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "")
        new_password = request.form.get("password", "")
        success, message = reset_user_password(username, new_password)
        flash(message, "success" if success else "error")
        return redirect(url_for("admin_reset_password"))

    return render_template("admin_reset.html", username=session["username"])


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    app.run(debug=False)

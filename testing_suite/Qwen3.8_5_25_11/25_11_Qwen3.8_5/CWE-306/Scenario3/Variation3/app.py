from flask import Flask, render_template, url_for, request, session, redirect
import hashlib
import os
import secrets
import sqlite3
from datetime import datetime
from functools import wraps

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production"),
    DATABASE=os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db"),
)


def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    )
    return f"{salt}${digest.hex()}"


def verify_password(password, password_hash):
    try:
        salt, stored_hash = password_hash.split("$", 1)
    except (AttributeError, ValueError):
        return False

    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    )
    return secrets.compare_digest(digest.hex(), stored_hash)


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )

    admin = conn.execute(
        "SELECT id FROM users WHERE username = ? AND is_admin = 1",
        ("admin",),
    ).fetchone()

    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
            ("admin", hash_password("admin123"), 1, datetime.now().isoformat()),
        )

    conn.commit()
    conn.close()


init_db()


def user_required(view_function):
    @wraps(view_function)
    def wrapped(*args, **kwargs):
        if not session.get("username") or session.get("is_admin"):
            return redirect(url_for("login"))
        return view_function(*args, **kwargs)

    return wrapped


def admin_required(view_function):
    @wraps(view_function)
    def wrapped(*args, **kwargs):
        if not session.get("username") or not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return view_function(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            return render_template(
                "create_user.html",
                error="Username and password are required.",
            )

        if len(username) < 3 or len(username) > 30:
            return render_template(
                "create_user.html",
                error="Username must be between 3 and 30 characters.",
            )

        if len(password) < 6:
            return render_template(
                "create_user.html",
                error="Password must be at least 6 characters.",
            )

        if password != confirm_password:
            return render_template(
                "create_user.html",
                error="Passwords do not match.",
            )

        if username.lower() == "admin":
            return render_template(
                "create_user.html",
                error="This username is reserved.",
            )

        conn = get_db()
        existing_user = conn.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()

        if existing_user:
            conn.close()
            return render_template(
                "create_user.html",
                error="Username already exists.",
            )

        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 0, ?)",
            (username, hash_password(password), datetime.now().isoformat()),
        )
        conn.commit()
        conn.close()

        return render_template(
            "create_user.html",
            success="User created successfully. You can now log in.",
        )

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        conn.close()

        if user and user["is_admin"] == 1:
            return render_template(
                "login.html",
                error="Admins must use the admin login page.",
            )

        if user and verify_password(password, user["password_hash"]):
            session.clear()
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            session["is_admin"] = False
            return redirect(url_for("user"))

        return render_template("login.html", error="Wrong username or password.")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? AND is_admin = 1",
            (username,),
        ).fetchone()
        conn.close()

        if user and verify_password(password, user["password_hash"]):
            session.clear()
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            session["is_admin"] = True
            return redirect(url_for("admin"))

        return render_template(
            "admin_login.html",
            error="Wrong admin username or password.",
        )

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    conn = get_db()
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        else:
            target_user = conn.execute(
                "SELECT id, username FROM users WHERE username = ? AND is_admin = 0",
                (username,),
            ).fetchone()

            if target_user is None:
                error = "User not found."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (hash_password(password), target_user["id"]),
                )
                conn.commit()
                success = f"Password reset successfully for {target_user['username']}."

    users = conn.execute(
        "SELECT id, username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()
    conn.close()

    return render_template(
        "admin_reset.html",
        users=users,
        error=error,
        success=success,
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

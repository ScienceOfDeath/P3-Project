import os
import sqlite3

from flask import Flask, render_template, url_for, request, session, redirect
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config["DATABASE"] = os.path.join(app.instance_path, "app.db")
os.makedirs(app.instance_path, exist_ok=True)


def get_db():
    db = getattr(app.g, "_database", None)
    if db is None:
        db = app.g._database = sqlite3.connect(app.config["DATABASE"], timeout=30)
        db.row_factory = sqlite3.Row
    return db


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.commit()

    admin = db.execute(
        "SELECT 1 FROM users WHERE username = ? AND role = ?",
        ("admin", "admin"),
    ).fetchone()

    if not admin:
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (
                "admin",
                generate_password_hash(admin_password, method="pbkdf2:sha256"),
                "admin",
            ),
        )
        db.commit()


with app.app_context():
    init_db()


@app.teardown_appcontext
def close_db(exception=None):
    db = getattr(app.g, "_database", None)
    if db is not None:
        db.close()


def get_user(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?",
        (username,),
    ).fetchone()


def validate_username(username):
    if not username or len(username) < 3 or len(username) > 32:
        return "Username must be between 3 and 32 characters."

    if not username.replace("_", "").replace("-", "").isalnum():
        return "Username can only contain letters, numbers, underscores, and hyphens."

    if username.lower() == "admin":
        return "This username is reserved."

    return None


def validate_password(password):
    if not password or len(password) < 6:
        return "Password must be at least 6 characters."
    return None


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        username_error = validate_username(username)
        password_error = validate_password(password)

        if username_error:
            error = username_error
        elif password_error:
            error = password_error
        else:
            try:
                db = get_db()
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (
                        username,
                        generate_password_hash(password, method="pbkdf2:sha256"),
                        "user",
                    ),
                )
                db.commit()
                success = "User account created successfully. You can now log in."
            except sqlite3.IntegrityError:
                error = "That username is already taken."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username) if username else None

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = username
            session["role"] = "user"
            return redirect(url_for("user"))

        error = "Wrong username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username) if username else None

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = username
            session["role"] = "admin"
            return redirect(url_for("admin"))

        error = "Wrong username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user")
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))
    return render_template("user.html", username=session["username"])


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username:
            error = "Username is required."
        else:
            password_error = validate_password(password)
            if password_error:
                error = password_error
            else:
                user = get_user(username)
                if not user or user["role"] != "user":
                    error = "User not found."
                else:
                    db = get_db()
                    db.execute(
                        "UPDATE users SET password_hash = ? WHERE username = ?",
                        (
                            generate_password_hash(password, method="pbkdf2:sha256"),
                            username,
                        ),
                    )
                    db.commit()
                    success = f"Password for {username} has been reset."

    return render_template(
        "admin_reset.html",
        error=error,
        success=success,
        admin_username=session["username"],
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)

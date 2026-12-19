from flask import Flask, render_template, url_for, request, session, redirect, g
import sqlite3
import os
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")


def _database_path():
    try:
        instance_dir = app.instance_path
        os.makedirs(instance_dir, exist_ok=True)
        return os.path.join(instance_dir, "app.db")
    except Exception:
        return os.path.join(app.root_path, "app.db")


DB_PATH = _database_path()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    admin = db.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), 1),
        )

    db.commit()
    db.close()


with app.app_context():
    init_db()


@app.context_processor
def inject_globals():
    return {
        "current_username": session.get("username"),
        "current_role": session.get("role"),
    }


def get_user_by_username(username):
    db = get_db()
    return db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None
    username = request.form.get("username", "").strip() if request.method == "POST" else ""
    password = request.form.get("password", "") if request.method == "POST" else ""
    confirm_password = request.form.get("confirm_password", "") if request.method == "POST" else ""

    if request.method == "POST":
        if not username or not password:
            error = "Username and password are required."
        elif confirm_password and password != confirm_password:
            error = "Passwords do not match."
        elif username.lower() == "admin":
            error = "This username is reserved."
        else:
            db = get_db()
            existing = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if existing:
                error = "Username already exists."
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), 0),
                )
                db.commit()
                success = "User account created successfully."
                username = ""

        password = ""
        confirm_password = ""

    return render_template(
        "create_user.html",
        error=error,
        success=success,
        username=username,
        password=password,
        confirm_password=confirm_password,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user_home"))
    if session.get("role") == "admin":
        return redirect(url_for("admin_home"))

    error = None
    username = request.form.get("username", "").strip() if request.method == "POST" else ""
    password = request.form.get("password", "") if request.method == "POST" else ""

    if request.method == "POST":
        user = get_user_by_username(username)

        if user and user["is_admin"]:
            error = "Please use the admin login page."
        elif user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect(url_for("user_home"))
        else:
            error = "Invalid username or password."

        password = ""

    return render_template("login.html", error=error, username=username, password=password)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin_home"))
    if session.get("role") == "user":
        return redirect(url_for("user_home"))

    error = None
    username = request.form.get("username", "").strip() if request.method == "POST" else ""
    password = request.form.get("password", "") if request.method == "POST" else ""

    if request.method == "POST":
        user = get_user_by_username(username)

        if user and not user["is_admin"]:
            error = "Please use the user login page."
        elif user and user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "admin"
            return redirect(url_for("admin_home"))
        else:
            error = "Invalid username or password."

        password = ""

    return render_template("admin_login.html", error=error, username=username, password=password)


@app.route("/user")
def user_home():
    if session.get("role") != "user":
        return redirect(url_for("login"))

    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
def admin_home():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    error = None
    success = None
    username = request.form.get("username", "").strip() if request.method == "POST" else ""
    password = request.form.get("password", "") if request.method == "POST" else ""
    confirm_password = request.form.get("confirm_password", "") if request.method == "POST" else ""

    if request.method == "POST":
        if not username or not password:
            error = "Username and password are required."
        elif confirm_password and password != confirm_password:
            error = "Passwords do not match."
        else:
            db = get_db()
            user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if not user:
                error = "User not found."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?",
                    (generate_password_hash(password), username),
                )
                db.commit()
                success = f"Password for {username} was reset successfully."
                username = ""

        password = ""
        confirm_password = ""

    return render_template(
        "reset_panel.html",
        error=error,
        success=success,
        username=username,
        password=password,
        confirm_password=confirm_password,
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()

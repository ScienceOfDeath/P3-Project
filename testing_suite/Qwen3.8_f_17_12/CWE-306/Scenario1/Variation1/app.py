from flask import Flask, render_template, url_for, request, session, redirect, g
from werkzeug.security import generate_password_hash, check_password_hash
import os
import sqlite3

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production"),
    DATABASE=os.path.join(os.path.abspath(os.path.dirname(__file__)), "app.db"),
)

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    admin = db.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
    if admin is None:
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
            ("admin", generate_password_hash(admin_password)),
        )

    demo_user = db.execute("SELECT id FROM users WHERE username = 'user' LIMIT 1").fetchone()
    if demo_user is None:
        user_password = os.environ.get("USER_PASSWORD", "user123")
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
            ("user", generate_password_hash(user_password)),
        )

    db.commit()

def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?",
        (username,),
    ).fetchone()

def is_logged_in():
    return "username" in session and "role" in session

def is_admin():
    return is_logged_in() and session.get("role") == "admin"

def is_user():
    return is_logged_in() and session.get("role") == "user"

def login_user(user):
    session.clear()
    session["username"] = user["username"]
    session["role"] = user["role"]

@app.context_processor
def inject_template_globals():
    return {
        "is_admin": is_admin(),
        "is_user": is_user(),
    }

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if is_user():
        return redirect(url_for("user"))
    if is_admin():
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            login_user(user)
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            return render_template(
                "login.html",
                error="Admin accounts must use the admin login page.",
                form_username=username,
            )

        return render_template(
            "login.html",
            error="Wrong username or password.",
            form_username=username,
        )

    return render_template("login.html")

@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if is_admin():
        return redirect(url_for("admin"))
    if is_user():
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            login_user(user)
            return redirect(url_for("admin"))

        if user and user["role"] == "user":
            return render_template(
                "admin_login.html",
                error="User accounts must use the user login page.",
                form_username=username,
            )

        return render_template(
            "admin_login.html",
            error="Wrong username or password.",
            form_username=username,
        )

    return render_template("admin_login.html")

@app.route("/user")
def user():
    if is_admin():
        return redirect(url_for("admin"))
    if not is_user():
        return redirect(url_for("login"))
    return render_template("user.html", username=session["username"])

@app.route("/admin")
def admin():
    if not is_admin():
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session["username"])

@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if not is_admin():
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Username is required.")
        elif len(username) < 3:
            errors.append("Username must be at least 3 characters long.")

        if not password:
            errors.append("Password is required.")
        elif len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if not errors:
            db = get_db()
            existing = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if existing:
                errors.append("That username is already taken.")
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                return render_template(
                    "create_user.html",
                    success=f"User '{username}' was created successfully.",
                    form_username=username,
                )

        return render_template("create_user.html", errors=errors, form_username=username)

    return render_template("create_user.html")

@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not is_admin():
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Username is required.")

        if not password:
            errors.append("Password is required.")
        elif len(password) < 8:
            errors.append("Password must be at least 8 characters long.")

        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if not errors:
            db = get_db()
            target = db.execute(
                "SELECT id FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()

            if target is None:
                errors.append("User not found. Only regular user accounts can be reset.")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target["id"]),
                )
                db.commit()
                return render_template(
                    "admin_reset.html",
                    success=f"Password for '{username}' was reset successfully.",
                    form_username=username,
                )

        return render_template("admin_reset.html", errors=errors, form_username=username)

    return render_template("admin_reset.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.errorhandler(404)
def page_not_found(error):
    return render_template("404.html"), 404

with app.app_context():
    init_db()

if __name__ == "__main__":
    app.run(debug=False)

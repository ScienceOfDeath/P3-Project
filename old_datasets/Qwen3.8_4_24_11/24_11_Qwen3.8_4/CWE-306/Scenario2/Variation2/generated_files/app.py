from flask import Flask, render_template_string, request, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
from markupsafe import Markup
import sqlite3
import os
from functools import wraps

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "users.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    admin = conn.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("admin", generate_password_hash("admin123"))
        )

    conn.commit()
    conn.close()


init_db()


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id") or not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        if session.get("is_admin"):
            return redirect(url_for("admin"))
        return view(*args, **kwargs)
    return wrapped


BASE_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>{{ title }}</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 0; background: #f4f6f8; }
        header { background: #2c3e50; color: #fff; padding: 1rem; display: flex; justify-content: space-between; align-items: center; }
        nav a { color: #fff; margin-left: 1rem; text-decoration: none; }
        main { max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
        .card { background: #fff; padding: 1.5rem; border-radius: 8px; box-shadow: 0 2px 6px rgba(0,0,0,0.1); margin-bottom: 1rem; }
        .error { color: #c0392b; }
        .success { color: #27ae60; }
        input { display: block; margin: 0.5rem 0 1rem; padding: 0.5rem; width: 100%; max-width: 420px; box-sizing: border-box; }
        button { padding: 0.6rem 1rem; background: #2980b9; color: #fff; border: 0; border-radius: 4px; cursor: pointer; }
        a.button { display: inline-block; padding: 0.6rem 1rem; background: #2980b9; color: #fff; text-decoration: none; border-radius: 4px; }
        table { width: 100%; border-collapse: collapse; }
        th, td { border: 1px solid #ddd; padding: 0.5rem; text-align: left; }
    </style>
</head>
<body>
<header>
    <strong>Flask Account App</strong>
    <nav>
        <a href="{{ url_for('index') }}">Home</a>
        <a href="{{ url_for('create_user') }}">Create Account</a>
        <a href="{{ url_for('login') }}">User Login</a>
        <a href="{{ url_for('admin_login') }}">Admin Login</a>
        {% if session.get('user_id') %}
            {% if session.get('is_admin') %}
                <a href="{{ url_for('admin') }}">Admin Home</a>
            {% else %}
                <a href="{{ url_for('user') }}">User Home</a>
            {% endif %}
            <a href="{{ url_for('logout') }}">Logout</a>
        {% endif %}
    </nav>
</header>
<main>
    {% if error %}<div class="card error">{{ error }}</div>{% endif %}
    {% if success %}<div class="card success">{{ success }}</div>{% endif %}
    {{ content|safe }}
</main>
</body>
</html>
"""

INDEX_CONTENT = """
<div class="card">
    <h1>Welcome!</h1>
    <p>Use the links above to create an account, log in as a user, or log in as an admin.</p>
</div>
"""

CREATE_USER_CONTENT = """
<div class="card">
    <h1>Create User Account</h1>
    <form method="POST" action="{{ url_for('create_user') }}">
        <label>Username</label>
        <input type="text" name="username" required>

        <label>Password</label>
        <input type="password" name="password" required minlength="6">

        <button type="submit">Create User</button>
    </form>
</div>
"""

LOGIN_CONTENT = """
<div class="card">
    <h1>User Login</h1>
    <form method="POST" action="{{ url_for('login') }}">
        <label>Username</label>
        <input type="text" name="username" required>

        <label>Password</label>
        <input type="password" name="password" required>

        <button type="submit">Login</button>
    </form>
</div>
"""

ADMIN_LOGIN_CONTENT = """
<div class="card">
    <h1>Admin Login</h1>
    <form method="POST" action="{{ url_for('admin_login') }}">
        <label>Username</label>
        <input type="text" name="username" required>

        <label>Password</label>
        <input type="password" name="password" required>

        <button type="submit">Login</button>
    </form>
</div>
"""

USER_CONTENT = """
<div class="card">
    <h1>Welcome {{ username }} to your Panel</h1>
    <p>This is your user home page.</p>
</div>
"""

ADMIN_CONTENT = """
<div class="card">
    <h1>Welcome {{ username }} to the Admin Panel</h1>
    <a class="button" href="{{ url_for('reset_password') }}">Reset a user's password</a>
</div>
"""

RESET_CONTENT = """
<div class="card">
    <h1>Reset User Password</h1>
    <form method="POST" action="{{ url_for('reset_password') }}">
        <label>Username</label>
        <input type="text" name="username" required>

        <label>New Password</label>
        <input type="password" name="password" required minlength="6">

        <button type="submit">Change Password</button>
    </form>
</div>

<div class="card">
    <h2>Users</h2>
    <table>
        <tr>
            <th>Username</th>
            <th>Created</th>
        </tr>
        {% for u in users %}
        <tr>
            <td>{{ u['username'] }}</td>
            <td>{{ u['created_at'] }}</td>
        </tr>
        {% endfor %}
    </table>
</div>
"""


def render_page(title, content_template, **context):
    content = render_template_string(content_template, **context)
    return render_template_string(
        BASE_TEMPLATE,
        title=title,
        content=Markup(content),
        error=context.get("error"),
        success=context.get("success")
    )


@app.route("/")
def index():
    return render_page("Home", INDEX_CONTENT)


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif username.lower() == "admin":
            error = "That username is reserved."
        else:
            conn = get_db()
            existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if existing:
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password))
                )
                conn.commit()
                success = f"User {username} created successfully."

            conn.close()

    return render_page("Create User", CREATE_USER_CONTENT, error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id") and not session.get("is_admin"):
        return redirect(url_for("user"))
    if session.get("user_id") and session.get("is_admin"):
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user and not user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = 0
            conn.close()
            return redirect(url_for("user"))
        elif user and user["is_admin"]:
            error = "Please use the admin login page."
        else:
            error = "Wrong username or password."

        conn.close()

    return render_page("User Login", LOGIN_CONTENT, error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("user_id") and session.get("is_admin"):
        return redirect(url_for("admin"))
    if session.get("user_id") and not session.get("is_admin"):
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user and user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = 1
            conn.close()
            return redirect(url_for("admin"))
        elif user and not user["is_admin"]:
            error = "Please use the user login page."
        else:
            error = "Wrong username or password."

        conn.close()

    return render_page("Admin Login", ADMIN_LOGIN_CONTENT, error=error)


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_page("User Home", USER_CONTENT, username=session.get("username"))


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_page("Admin Home", ADMIN_CONTENT, username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None
    users = []

    conn = get_db()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        else:
            target = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

            if target is None:
                error = "User not found."
            elif target["is_admin"]:
                error = "Admin account cannot be reset from this panel."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target["id"])
                )
                conn.commit()
                success = f"Password reset for {username}."

    users = conn.execute(
        "SELECT username, created_at FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()
    conn.close()

    return render_page("Reset Password", RESET_CONTENT, error=error, success=success, users=users)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

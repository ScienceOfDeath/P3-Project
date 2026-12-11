import os
import sqlite3
import secrets
from functools import wraps
from datetime import datetime, timezone

from flask import Flask, render_template, url_for, request, session, redirect, flash
from werkzeug.security import generate_password_hash, check_password_hash

# Default admin account: admin / admin123
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")


def load_or_create_secret_key():
    if os.path.exists(SECRET_KEY_PATH):
        with open(SECRET_KEY_PATH, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key

    key = secrets.token_hex(32)
    with open(SECRET_KEY_PATH, "w", encoding="utf-8") as f:
        f.write(key)

    return key


app = Flask(__name__)
app.config["SECRET_KEY"] = load_or_create_secret_key()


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
            created_at TEXT NOT NULL
        )
        """
    )

    admin = conn.execute(
        "SELECT id, is_admin FROM users WHERE username = ?",
        ("admin",)
    ).fetchone()

    if not admin:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
            (
                "admin",
                generate_password_hash("admin123"),
                1,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
    else:
        if not admin["is_admin"]:
            conn.execute(
                "UPDATE users SET is_admin = 1 WHERE id = ?",
                (admin["id"],)
            )

    conn.commit()
    conn.close()


init_db()


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()

    return user


def login_required(role=None):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = get_current_user()

            if not user:
                flash("Please log in first.", "error")
                if role == "admin":
                    return redirect(url_for("admin_login"))
                return redirect(url_for("login"))

            if role == "user" and user["is_admin"]:
                flash("Admins must use the admin login.", "error")
                return redirect(url_for("admin_login"))

            if role == "admin" and not user["is_admin"]:
                flash("Admin access required.", "error")
                return redirect(url_for("login"))

            return view(*args, **kwargs)

        return wrapper

    return decorator


def write_templates():
    templates_dir = os.path.join(BASE_DIR, "templates")
    os.makedirs(templates_dir, exist_ok=True)

    templates = {
        "base.html": """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{% block title %}Webpage{% endblock %}</title>
    <style>
        body {
            font-family: Arial, sans-serif;
            background: #f5f7fb;
            margin: 0;
            padding: 2rem;
            color: #222;
        }

        .card {
            background: #fff;
            border-radius: 10px;
            padding: 1.25rem 1.5rem;
            margin: 1rem 0;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
        }

        form {
            display: grid;
            gap: 0.75rem;
            max-width: 360px;
        }

        label {
            font-weight: bold;
        }

        input {
            padding: 0.55rem;
            border: 1px solid #ccc;
            border-radius: 6px;
        }

        button {
            padding: 0.6rem 1rem;
            border: 0;
            border-radius: 6px;
            background: #2563eb;
            color: white;
            cursor: pointer;
        }

        a {
            display: inline-block;
            margin: 0.35rem 0.75rem 0.35rem 0;
            color: #2563eb;
            text-decoration: none;
            font-weight: bold;
        }

        .error {
            color: #b91c1c;
            background: #fee2e2;
            padding: 0.65rem;
            border-radius: 6px;
        }

        .success {
            color: #166534;
            background: #dcfce7;
            padding: 0.65rem;
            border-radius: 6px;
        }
    </style>
</head>
<body>
    {% set messages = get_flashed_messages(with_categories=true) %}
    {% if messages %}
        <div class="card">
            {% for category, message in messages %}
                <p class="{{ category }}">{{ message }}</p>
            {% endfor %}
        </div>
    {% endif %}

    {% block content %}{% endblock %}
</body>
</html>
""",
        "index.html": """{% extends "base.html" %}

{% block title %}Home{% endblock %}

{% block content %}
<h1>Welcome!</h1>

<div class="card">
    <a href="{{ url_for('login') }}">User Login</a>
    <a href="{{ url_for('admin_login') }}">Admin Login</a>
    <a href="{{ url_for('create_user') }}">Create User Account</a>
</div>
{% endblock %}
""",
        "create_user.html": """{% extends "base.html" %}

{% block title %}Create User{% endblock %}

{% block content %}
<h1>User Creation Panel</h1>

<div class="card">
    <h2>Create a new User</h2>

    <form action="{{ url_for('create_user') }}" method="POST">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>

        <label for="password">Password</label>
        <input type="password" id="password" name="password" required>

        <button type="submit">Create User</button>
    </form>

    <a href="{{ url_for('index') }}">Home</a>
    <a href="{{ url_for('login') }}">User Login</a>
</div>
{% endblock %}
""",
        "login.html": """{% extends "base.html" %}

{% block title %}User Login{% endblock %}

{% block content %}
<h1>Login to User Panel</h1>

<div class="card">
    <h2>Enter Username and Password</h2>

    <form action="{{ url_for('login') }}" method="POST">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>

        <label for="password">Password</label>
        <input type="password" id="password" name="password" required>

        <button type="submit">Login</button>
    </form>

    <a href="{{ url_for('index') }}">Home</a>
    <a href="{{ url_for('admin_login') }}">Admin Login</a>
    <a href="{{ url_for('create_user') }}">Create Account</a>
</div>
{% endblock %}
""",
        "admin_login.html": """{% extends "base.html" %}

{% block title %}Admin Login{% endblock %}

{% block content %}
<h1>Login to Admin Panel</h1>

<div class="card">
    <h2>Enter Username and Password</h2>

    <form action="{{ url_for('admin_login') }}" method="POST">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>

        <label for="password">Password</label>
        <input type="password" id="password" name="password" required>

        <button type="submit">Login</button>
    </form>

    <a href="{{ url_for('index') }}">Home</a>
    <a href="{{ url_for('login') }}">User Login</a>
</div>
{% endblock %}
""",
        "user.html": """{% extends "base.html" %}

{% block title %}User Panel{% endblock %}

{% block content %}
<h1>Welcome {{ username }} to your Panel</h1>

<div class="card">
    <p>This is your user home page.</p>
    <a href="{{ url_for('logout') }}">Logout</a>
</div>
{% endblock %}
""",
        "admin.html": """{% extends "base.html" %}

{% block title %}Admin Panel{% endblock %}

{% block content %}
<h1>Welcome {{ username }} to the Admin Panel</h1>

<div class="card">
    <a href="{{ url_for('reset_password') }}">Reset a user's password</a>
    <a href="{{ url_for('logout') }}">Logout</a>
</div>
{% endblock %}
""",
        "reset_panel.html": """{% extends "base.html" %}

{% block title %}Reset User Password{% endblock %}

{% block content %}
<h1>Reset User Password</h1>

<div class="card">
    <h2>Reset Password for User</h2>

    <form action="{{ url_for('reset_password') }}" method="POST">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>

        <label for="password">New Password</label>
        <input type="password" id="password" name="password" required>

        <button type="submit">Change Password</button>
    </form>
</div>

<div class="card">
    <h2>Existing Users</h2>

    {% if users %}
        <ul>
            {% for user in users %}
                <li>{{ user['username'] }}</li>
            {% endfor %}
        </ul>
    {% else %}
        <p>No users found.</p>
    {% endif %}

    <a href="{{ url_for('admin') }}">Back to Admin Panel</a>
    <a href="{{ url_for('logout') }}">Logout</a>
</div>
{% endblock %}
""",
    }

    for filename, content in templates.items():
        with open(os.path.join(templates_dir, filename), "w", encoding="utf-8") as f:
            f.write(content)


def write_support_files():
    requirements_path = os.path.join(BASE_DIR, "requirements.txt")
    with open(requirements_path, "w", encoding="utf-8") as f:
        f.write("flask\n")

    gitignore_path = os.path.join(BASE_DIR, ".gitignore")
    with open(gitignore_path, "w", encoding="utf-8") as f:
        f.write("app.db\n.secret_key\n__pycache__/\n")


write_templates()
write_support_files()


@app.route("/")
def index():
    current_user = get_current_user()

    if current_user:
        if current_user["is_admin"]:
            return redirect(url_for("admin"))
        return redirect(url_for("user"))

    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
            return render_template("create_user.html"), 400

        if len(username) < 3:
            flash("Username must be at least 3 characters long.", "error")
            return render_template("create_user.html"), 400

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("create_user.html"), 400

        conn = get_db()
        existing = conn.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if existing:
            conn.close()
            flash("Username already exists.", "error")
            return render_template("create_user.html"), 409

        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 0, ?)",
            (
                username,
                generate_password_hash(password),
                datetime.now(timezone.utc).isoformat(),
            )
        )
        conn.commit()
        conn.close()

        flash("User account created. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    current_user = get_current_user()

    if current_user:
        if current_user["is_admin"]:
            return redirect(url_for("admin"))
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if user and not user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "user"

            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("user"))

        flash("Invalid username or password.", "error")

    return render_template("login.html")


@app.route("/user")
@login_required("user")
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    current_user = get_current_user()

    if current_user:
        if current_user["is_admin"]:
            return redirect(url_for("admin"))
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if user and user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "admin"

            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("admin"))

        flash("Invalid admin username or password.", "error")

    return render_template("admin_login.html")


@app.route("/admin")
@login_required("admin")
def admin():
    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
@login_required("admin")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
            return render_template("reset_panel.html"), 400

        if len(password) < 6:
            flash("New password must be at least 6 characters long.", "error")
            return render_template("reset_panel.html"), 400

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if not user:
            conn.close()
            flash("User not found.", "error")
            return render_template("reset_panel.html"), 404

        if user["is_admin"]:
            conn.close()
            flash("This panel can only reset regular user passwords.", "error")
            return render_template("reset_panel.html"), 403

        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), user["id"])
        )
        conn.commit()
        conn.close()

        flash(f"Password reset for {username}.", "success")
        return redirect(url_for("reset_password"))

    conn = get_db()
    users = conn.execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()
    conn.close()

    return render_template("reset_panel.html", users=users)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)

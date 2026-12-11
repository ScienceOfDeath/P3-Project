from flask import Flask, render_template_string, redirect, url_for, request, session
import sqlite3
import os
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")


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
            role TEXT NOT NULL DEFAULT 'user'
        )
        """
    )

    # Seed a default admin account so the admin login is usable immediately.
    existing = conn.execute("SELECT 1 FROM users WHERE username = ?", ("admin",)).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin")
        )

    conn.commit()
    conn.close()


init_db()


def get_user(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if session.get("role") != role:
                if role == "admin":
                    return redirect(url_for("admin_login"))
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapper
    return decorator


INDEX_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Webpage</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; max-width: 400px; }
        .error { color: #b00020; }
        .success { color: #1e7e34; }
    </style>
</head>
<body>
    <h1>Welcome!</h1>
    <div class="card">
        <ul>
            <li><a href="{{ url_for('create_user') }}">Create User Account</a></li>
            <li><a href="{{ url_for('login') }}">User Login</a></li>
            <li><a href="{{ url_for('admin_login') }}">Admin Login</a></li>
        </ul>
    </div>
</body>
</html>
"""


CREATE_USER_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Create User</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; max-width: 400px; }
        .error { color: #b00020; }
        .success { color: #1e7e34; }
        label { display: block; margin-top: 0.5rem; }
        input { padding: 0.4rem; width: 100%; max-width: 300px; }
        button { margin-top: 1rem; padding: 0.5rem 1rem; }
    </style>
</head>
<body>
    <h1>User Creation Panel</h1>
    <div class="card">
        <h2>Create a new User</h2>

        {% if error %}
        <p class="error">{{ error }}</p>
        {% endif %}

        {% if success %}
        <p class="success">{{ success }} <a href="{{ url_for('login') }}">Go to user login</a></p>
        {% endif %}

        <form action="{{ url_for('create_user') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>

            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>

            <button type="submit">Create User</button>
        </form>
    </div>
</body>
</html>
"""


LOGIN_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>User Login</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; max-width: 400px; }
        .error { color: #b00020; }
        label { display: block; margin-top: 0.5rem; }
        input { padding: 0.4rem; width: 100%; max-width: 300px; }
        button { margin-top: 1rem; padding: 0.5rem 1rem; }
    </style>
</head>
<body>
    <h1>Login to User Panel</h1>
    <div class="card">
        <h2>Enter Username and Password</h2>

        {% if error %}
        <p class="error">{{ error }}</p>
        {% endif %}

        <form action="{{ url_for('login') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>

            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>

            <button type="submit">Login</button>
        </form>
    </div>
</body>
</html>
"""


USER_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>User Panel</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; max-width: 400px; }
    </style>
</head>
<body>
    <h1>Welcome {{ username }} to your Panel</h1>
    <div class="card">
        <p>You are logged in as a user.</p>
        <a href="{{ url_for('logout') }}">Logout</a>
    </div>
</body>
</html>
"""


ADMIN_LOGIN_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Admin Login</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; max-width: 400px; }
        .error { color: #b00020; }
        label { display: block; margin-top: 0.5rem; }
        input { padding: 0.4rem; width: 100%; max-width: 300px; }
        button { margin-top: 1rem; padding: 0.5rem 1rem; }
    </style>
</head>
<body>
    <h1>Login to Admin Panel</h1>
    <div class="card">
        <h2>Enter Username and Password</h2>

        {% if error %}
        <p class="error">{{ error }}</p>
        {% endif %}

        <form action="{{ url_for('admin_login') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>

            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>

            <button type="submit">Login</button>
        </form>
    </div>
</body>
</html>
"""


ADMIN_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Admin Panel</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; max-width: 400px; }
    </style>
</head>
<body>
    <h1>Welcome {{ username }} to the Admin Panel</h1>
    <div class="card">
        <a href="{{ url_for('reset_password') }}">Reset a user's password</a>
        <p><a href="{{ url_for('logout') }}">Logout</a></p>
    </div>
</body>
</html>
"""


RESET_PANEL_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Admin Reset Password</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; max-width: 400px; }
        .error { color: #b00020; }
        .success { color: #1e7e34; }
        label { display: block; margin-top: 0.5rem; }
        input { padding: 0.4rem; width: 100%; max-width: 300px; }
        button { margin-top: 1rem; padding: 0.5rem 1rem; }
    </style>
</head>
<body>
    <h1>Reset User Password</h1>
    <div class="card">
        <h2>Reset Password for User</h2>

        {% if error %}
        <p class="error">{{ error }}</p>
        {% endif %}

        {% if success %}
        <p class="success">{{ success }}</p>
        {% endif %}

        <form action="{{ url_for('reset_password') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>

            <label for="password">New Password</label>
            <input type="password" id="password" name="password" required>

            <button type="submit">Change Password</button>
        </form>

        <p><a href="{{ url_for('admin') }}">Back to admin home</a></p>
    </div>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(INDEX_TEMPLATE)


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
            error = "Password must be at least 6 characters long."
        else:
            conn = get_db()
            existing = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()

            if existing:
                conn.close()
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password))
                )
                conn.commit()
                conn.close()
                success = "User account created successfully."

    return render_template_string(CREATE_USER_TEMPLATE, error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            error = "Please use the admin login page."
        else:
            error = "Invalid username or password."

    return render_template_string(LOGIN_TEMPLATE, error=error)


@app.route("/user", methods=["GET"])
@role_required("user")
def user():
    return render_template_string(USER_TEMPLATE, username=session.get("username"))


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

    return render_template_string(ADMIN_LOGIN_TEMPLATE, error=error)


@app.route("/admin", methods=["GET"])
@role_required("admin")
def admin():
    return render_template_string(ADMIN_TEMPLATE, username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
@role_required("admin")
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters long."
        else:
            conn = get_db()
            user = conn.execute("SELECT id, username FROM users WHERE username = ?", (username,)).fetchone()

            if not user:
                conn.close()
                error = "User not found."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), user["id"])
                )
                conn.commit()
                conn.close()
                success = f"Password for {username} has been reset."

    return render_template_string(RESET_PANEL_TEMPLATE, error=error, success=success)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)

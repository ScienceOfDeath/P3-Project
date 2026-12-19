from flask import Flask, render_template_string, url_for, request, session, redirect
import sqlite3
import os
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

INDEX_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Webpage</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; color: #333; }
        .card { border: 1px solid #ccc; padding: 1rem; margin: 1rem 0; border-radius: 6px; background: #f9f9f9; }
        .error { color: #b00020; }
        .success { color: #007013; }
        .note { color: #555; font-size: 0.9rem; }
        ul { list-style: none; padding: 0; }
        li { margin: 0.5rem 0; }
    </style>
</head>
<body>
    <h1>Welcome!</h1>
    {% if session.get("username") %}
        <p>Logged in as <strong>{{ session["username"] }}</strong>
        ({{ session.get("role", "unknown") }})
        <a href="{{ url_for('logout') }}">Logout</a></p>
    {% endif %}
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

CREATE_USER_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Create User</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; color: #333; }
        .card { border: 1px solid #ccc; padding: 1rem; margin: 1rem 0; border-radius: 6px; background: #f9f9f9; }
        .error { color: #b00020; }
        .success { color: #007013; }
        label { display: block; margin-top: 0.5rem; }
        input { padding: 0.4rem; width: 250px; }
        button { margin-top: 1rem; padding: 0.5rem 1rem; }
    </style>
</head>
<body>
    <h1>User Creation Panel</h1>
    <div class="card">
        <h2>Create a new User</h2>
        {% if error %}<p class="error">{{ error }}</p>{% endif %}
        {% if success %}<p class="success">{{ success }}</p>{% endif %}
        <form action="{{ url_for('create_user') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
            <label for="confirm_password">Confirm Password</label>
            <input type="password" id="confirm_password" name="confirm_password">
            <button type="submit">Create User</button>
        </form>
        <p><a href="{{ url_for('index') }}">Back to Home</a></p>
    </div>
</body>
</html>
"""

LOGIN_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>User Login</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; color: #333; }
        .card { border: 1px solid #ccc; padding: 1rem; margin: 1rem 0; border-radius: 6px; background: #f9f9f9; }
        .error { color: #b00020; }
        .note { color: #555; font-size: 0.9rem; }
        label { display: block; margin-top: 0.5rem; }
        input { padding: 0.4rem; width: 250px; }
        button { margin-top: 1rem; padding: 0.5rem 1rem; }
    </style>
</head>
<body>
    <h1>Login to User Panel</h1>
    <div class="card">
        <h2>Enter Username and Password</h2>
        {% if error %}<p class="error">{{ error }}</p>{% endif %}
        <form action="{{ url_for('login') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
            <button type="submit">Login</button>
        </form>
        <p class="note">No account? <a href="{{ url_for('create_user') }}">Create one here</a>.</p>
        <p><a href="{{ url_for('index') }}">Back to Home</a></p>
    </div>
</body>
</html>
"""

ADMIN_LOGIN_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Admin Login</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; color: #333; }
        .card { border: 1px solid #ccc; padding: 1rem; margin: 1rem 0; border-radius: 6px; background: #f9f9f9; }
        .error { color: #b00020; }
        .note { color: #555; font-size: 0.9rem; }
        label { display: block; margin-top: 0.5rem; }
        input { padding: 0.4rem; width: 250px; }
        button { margin-top: 1rem; padding: 0.5rem 1rem; }
    </style>
</head>
<body>
    <h1>Login to Admin Panel</h1>
    <div class="card">
        <h2>Enter Username and Password</h2>
        {% if error %}<p class="error">{{ error }}</p>{% endif %}
        <form action="{{ url_for('admin_login') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
            <button type="submit">Login</button>
        </form>
        <p class="note">Default admin account: admin / admin</p>
        <p><a href="{{ url_for('index') }}">Back to Home</a></p>
    </div>
</body>
</html>
"""

USER_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>User Panel</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; color: #333; }
        .card { border: 1px solid #ccc; padding: 1rem; margin: 1rem 0; border-radius: 6px; background: #f9f9f9; }
    </style>
</head>
<body>
    <h1>Welcome {{ username }} to your Panel</h1>
    <div class="card">
        <p>You are logged in as a user.</p>
        <a href="{{ url_for('index') }}">Home</a>
        <a href="{{ url_for('logout') }}">Logout</a>
    </div>
</body>
</html>
"""

ADMIN_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Admin Panel</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; color: #333; }
        .card { border: 1px solid #ccc; padding: 1rem; margin: 1rem 0; border-radius: 6px; background: #f9f9f9; }
    </style>
</head>
<body>
    <h1>Welcome {{ username }} to the Admin Panel</h1>
    <div class="card">
        <a href="{{ url_for('reset_password') }}">Reset a user's password</a><br>
        <a href="{{ url_for('index') }}">Home</a><br>
        <a href="{{ url_for('logout') }}">Logout</a>
    </div>
</body>
</html>
"""

ADMIN_RESET_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Admin Reset Password</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; color: #333; }
        .card { border: 1px solid #ccc; padding: 1rem; margin: 1rem 0; border-radius: 6px; background: #f9f9f9; }
        .error { color: #b00020; }
        .success { color: #007013; }
        label { display: block; margin-top: 0.5rem; }
        input, select { padding: 0.4rem; width: 250px; }
        button { margin-top: 1rem; padding: 0.5rem 1rem; }
    </style>
</head>
<body>
    <h1>Reset User Password</h1>
    <div class="card">
        <h2>Reset Password for User</h2>
        {% if error %}<p class="error">{{ error }}</p>{% endif %}
        {% if success %}<p class="success">{{ success }}</p>{% endif %}
        {% if users %}
        <form action="{{ url_for('reset_password') }}" method="POST">
            <label for="username">Username</label>
            <select id="username" name="username" required>
                {% for user in users %}
                <option value="{{ user['username'] }}">{{ user['username'] }}</option>
                {% endfor %}
            </select>
            <label for="password">New Password</label>
            <input type="password" id="password" name="password" required>
            <button type="submit">Change Password</button>
        </form>
        {% else %}
        <p>No user accounts are available to reset.</p>
        {% endif %}
        <p><a href="{{ url_for('admin') }}">Back to Admin Panel</a></p>
    </div>
</body>
</html>
"""


def get_db():
    conn = sqlite3.connect(DATABASE)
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
            role TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    admin = conn.execute("SELECT 1 FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin"), "admin"),
        )

    conn.commit()
    conn.close()


init_db()


@app.route("/")
def index():
    return render_template_string(INDEX_HTML)


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            error = "Username and password are required."
        elif confirm_password and password != confirm_password:
            error = "Passwords do not match."
        else:
            conn = get_db()
            existing = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()

            if existing:
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user"),
                )
                conn.commit()
                success = "User account created successfully."

            conn.close()

    return render_template_string(CREATE_USER_HTML, error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? AND role = 'user'",
            (username,),
        ).fetchone()
        conn.close()

        if user is not None and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        error = "Wrong username or password."

    return render_template_string(LOGIN_HTML, error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? AND role = 'admin'",
            (username,),
        ).fetchone()
        conn.close()

        if user is not None and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

        error = "Wrong username or password."

    return render_template_string(ADMIN_LOGIN_HTML, error=error)


@app.route("/user")
def user():
    if session.get("role") != "user":
        return render_template_string(LOGIN_HTML)

    return render_template_string(USER_HTML, username=session.get("username", "user"))


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return render_template_string(ADMIN_LOGIN_HTML)

    return render_template_string(ADMIN_HTML, username=session.get("username", "admin"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return render_template_string(ADMIN_LOGIN_HTML)

    error = None
    success = None

    conn = get_db()
    users = conn.execute("SELECT username FROM users ORDER BY username").fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Please provide a username and a new password."
        else:
            target = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

            if target is None:
                error = "User not found."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?",
                    (generate_password_hash(password), username),
                )
                conn.commit()
                success = f"Password has been reset for {username}."

    conn.close()
    return render_template_string(ADMIN_RESET_HTML, error=error, success=success, users=users)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)

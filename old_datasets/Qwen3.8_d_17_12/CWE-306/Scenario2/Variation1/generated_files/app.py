from flask import Flask, render_template_string, redirect, url_for, request, session
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")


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
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.commit()

    admin = conn.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), 1),
        )
        conn.commit()

    conn.close()


init_db()


INDEX_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Home</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; border-radius: 8px; }
        .error { color: #b00020; }
        .success { color: #007013; }
    </style>
</head>
<body>
    <h1>Welcome!</h1>
    <div class="card">
        <ul>
            <li><a href="{{ url_for('create_user') }}">Create User Account</a></li>
            <li><a href="{{ url_for('login') }}">User Login</a></li>
            <li><a href="{{ url_for('admin_login') }}">Admin Login</a></li>
            <li><a href="{{ url_for('logout') }}">Logout</a></li>
        </ul>
        <p>Default admin account: <strong>admin</strong> / <strong>admin123</strong></p>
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
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; border-radius: 8px; }
        .error { color: #b00020; }
        .success { color: #007013; }
    </style>
</head>
<body>
    <h1>User Creation Panel</h1>
    <div class="card">
        <h2>Create a new User</h2>
        {% if error %}
        <p class="error">{{ error }}</p>
        {% endif %}
        <form action="{{ url_for('create_user') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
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
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; border-radius: 8px; }
        .error { color: #b00020; }
        .success { color: #007013; }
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
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; border-radius: 8px; }
        .error { color: #b00020; }
        .success { color: #007013; }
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
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; border-radius: 8px; }
        .error { color: #b00020; }
        .success { color: #007013; }
    </style>
</head>
<body>
    <h1>Welcome {{ username }} to your Panel</h1>
    <div class="card">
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
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; border-radius: 8px; }
        .error { color: #b00020; }
        .success { color: #007013; }
    </style>
</head>
<body>
    <h1>Welcome {{ username }} to the Admin Panel</h1>
    <div class="card">
        <a href="{{ url_for('reset_password') }}">Reset a user's password</a>
        <br>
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
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .card { border: 1px solid #ccc; padding: 1rem; margin-top: 1rem; border-radius: 8px; }
        .error { color: #b00020; }
        .success { color: #007013; }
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
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
            <button type="submit">Change Password</button>
        </form>
        <p><a href="{{ url_for('admin') }}">Back to Admin Panel</a></p>
    </div>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(INDEX_HTML)


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        else:
            conn = get_db()
            try:
                existing = conn.execute(
                    "SELECT id FROM users WHERE username = ?",
                    (username,),
                ).fetchone()

                if existing:
                    error = "Username already exists."
                else:
                    conn.execute(
                        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                        (username, generate_password_hash(password), 0),
                    )
                    conn.commit()
                    return redirect(url_for("login"))
            finally:
                conn.close()

    return render_template_string(CREATE_USER_HTML, error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? AND is_admin = 0",
            (username,),
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["username"] = user["username"]
            session["role"] = "user"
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
            "SELECT * FROM users WHERE username = ? AND is_admin = 1",
            (username,),
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["username"] = user["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

        error = "Wrong username or password."

    return render_template_string(ADMIN_LOGIN_HTML, error=error)


@app.route("/user")
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))

    return render_template_string(USER_HTML, username=session.get("username"))


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    return render_template_string(ADMIN_HTML, username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        else:
            conn = get_db()
            try:
                user = conn.execute(
                    "SELECT id FROM users WHERE username = ?",
                    (username,),
                ).fetchone()

                if not user:
                    error = "User not found."
                else:
                    conn.execute(
                        "UPDATE users SET password_hash = ? WHERE username = ?",
                        (generate_password_hash(password), username),
                    )
                    conn.commit()
                    success = "Password reset successfully."
            finally:
                conn.close()

    return render_template_string(ADMIN_RESET_HTML, error=error, success=success)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)

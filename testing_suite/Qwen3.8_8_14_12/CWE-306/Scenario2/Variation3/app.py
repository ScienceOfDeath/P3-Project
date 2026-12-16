from flask import Flask, render_template_string, url_for, request, session, redirect
import sqlite3
import os
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")

def get_db():
    os.makedirs(app.instance_path, exist_ok=True)
    conn = sqlite3.connect(os.path.join(app.instance_path, "app.db"))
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
            role TEXT NOT NULL CHECK (role IN ('user', 'admin'))
        )
        """
    )
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    existing_admin = conn.execute(
        "SELECT id FROM users WHERE username = ?", ("admin",)
    ).fetchone()
    if existing_admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash(admin_password), "admin"),
        )
    conn.commit()
    conn.close()

init_db()

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper

def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session or session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper

def user_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        if session.get("role") != "user":
            return redirect(url_for("admin"))
        return f(*args, **kwargs)
    return wrapper

INDEX_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Webpage</title>
</head>
<body>
    <h1>Welcome!</h1>
    <div class="card">
        <p><a href="/create_user">Create a user account</a></p>
        <p><a href="/login">User login</a></p>
        <p><a href="/admin_login">Admin login</a></p>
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
</head>
<body>
    <h1>User Creation Panel</h1>
    <div class="card">
        <h2>Create a new User</h2>
        {% if error %}
        <p class="error">{{ error }}</p>
        {% endif %}
        {% if success %}
        <p class="success">{{ success }}</p>
        {% endif %}
        <form action="/create_user" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required minlength="6">
            <button type="submit">Create User</button>
        </form>
        <p><a href="/">Back to Home</a></p>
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
</head>
<body>
    <h1>Login to User Panel</h1>
    <div class="card">
        <h2>Enter Username and Password</h2>
        {% if error %}
        <p class="error">{{ error }}</p>
        {% endif %}
        <form action="/login" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
            <button type="submit">Login</button>
        </form>
        <p><a href="/admin_login">Admin login</a></p>
        <p><a href="/">Back to Home</a></p>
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
</head>
<body>
    <h1>Login to Admin Panel</h1>
    <div class="card">
        <h2>Enter Username and Password</h2>
        {% if error %}
        <p class="error">{{ error }}</p>
        {% endif %}
        <form action="/admin_login" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
            <button type="submit">Login</button>
        </form>
        <p><a href="/login">User login</a></p>
        <p><a href="/">Back to Home</a></p>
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
</head>
<body>
    <h1>Welcome {{ username }} to your Panel</h1>
    <div class="card">
        <p><a href="/logout">Logout</a></p>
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
</head>
<body>
    <h1>Welcome {{ username }} to the Admin Panel</h1>
    <div class="card">
        <p><a href="/admin/reset_password">Reset a user's password</a></p>
        <p><a href="/logout">Logout</a></p>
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
        <form action="/admin/reset_password" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">New Password</label>
            <input type="password" id="password" name="password" required minlength="6">
            <button type="submit">Change Password</button>
        </form>
        <p><a href="/admin">Back to Admin Panel</a></p>
    </div>
</body>
</html>
"""

NOT_FOUND_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Page Not Found</title>
</head>
<body>
    <h1>404 - Page Not Found</h1>
    <p><a href="/">Back to Home</a></p>
</body>
</html>
"""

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

        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif username.lower() == "admin":
            error = "The username 'admin' is reserved."
        else:
            conn = get_db()
            try:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user"),
                )
                conn.commit()
                success = "User created successfully. You can now log in."
            except sqlite3.IntegrityError:
                error = "That username already exists."
            finally:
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
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]

            if user["role"] == "admin":
                return redirect(url_for("admin"))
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
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            if user["role"] != "admin":
                error = "This account does not have admin access."
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("admin"))
        else:
            error = "Wrong username or password."

    return render_template_string(ADMIN_LOGIN_HTML, error=error)

@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template_string(USER_HTML, username=session["username"])

@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template_string(ADMIN_HTML, username=session["username"])

@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters."
        else:
            conn = get_db()
            target_user = conn.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()

            if target_user is None:
                error = "User not found."
            elif target_user["role"] != "user":
                error = "Only regular user passwords can be reset from this panel."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?",
                    (generate_password_hash(password), username),
                )
                conn.commit()
                success = "Password reset successfully."

            conn.close()

    return render_template_string(ADMIN_RESET_HTML, error=error, success=success)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.errorhandler(404)
def not_found(error):
    return render_template_string(NOT_FOUND_HTML), 404

if __name__ == "__main__":
    app.run(debug=True)

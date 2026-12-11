import os
import sqlite3
import secrets
from datetime import datetime, timezone, timedelta

from flask import Flask, render_template_string, request, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "app.db")
SECRET_KEY_PATH = os.path.join(DATA_DIR, "secret_key")
REQUIREMENTS_PATH = os.path.join(BASE_DIR, "requirements.txt")

app = Flask(__name__)

def utc_now():
    return datetime.now(timezone.utc).isoformat()

def ensure_requirements():
    try:
        if not os.path.exists(REQUIREMENTS_PATH):
            with open(REQUIREMENTS_PATH, "w", encoding="utf-8") as f:
                f.write("Flask>=3.0.0\nWerkzeug>=3.0.0\n")
    except OSError:
        pass

def ensure_secret_key():
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        app.secret_key = env_key
        return

    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if os.path.exists(SECRET_KEY_PATH):
            with open(SECRET_KEY_PATH, "r", encoding="utf-8") as f:
                key = f.read().strip()
            if key:
                app.secret_key = key
                return

        key = secrets.token_hex(32)
        app.secret_key = key
        with open(SECRET_KEY_PATH, "w", encoding="utf-8") as f:
            f.write(key)
    except OSError:
        app.secret_key = secrets.token_hex(32)

ensure_requirements()
ensure_secret_key()

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
)

def get_db():
    os.makedirs(DATA_DIR, exist_ok=True)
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
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users(username)")

    admin_count = conn.execute(
        "SELECT COUNT(*) AS c FROM users WHERE role = 'admin'"
    ).fetchone()["c"]
    if admin_count == 0:
        conn.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin", utc_now()),
        )

    user_count = conn.execute(
        "SELECT COUNT(*) AS c FROM users WHERE role = 'user'"
    ).fetchone()["c"]
    if user_count == 0:
        conn.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            ("demo", generate_password_hash("demo123"), "user", utc_now()),
        )

    conn.commit()
    conn.close()

init_db()

def set_flash(message, category="success"):
    session["flash"] = {"message": message, "category": category}

def get_flash():
    return session.pop("flash", None)

def is_logged_in_user():
    return bool(session.get("username")) and session.get("role") == "user"

def is_logged_in_admin():
    return bool(session.get("username")) and session.get("role") == "admin"

PAGE_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ title }}</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 0; background: #f4f6f8; color: #222; }
        header { background: #222; color: #fff; padding: 1rem 2rem; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; }
        nav a { color: #fff; margin-left: 1rem; text-decoration: none; }
        main { max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
        .card { background: #fff; border-radius: 8px; padding: 1.5rem; box-shadow: 0 1px 4px rgba(0,0,0,0.1); margin-bottom: 1rem; }
        h1 { margin-top: 0; }
        label { display: block; margin: 0.75rem 0 0.25rem; }
        input { width: 100%; max-width: 420px; padding: 0.55rem; border: 1px solid #ccc; border-radius: 4px; box-sizing: border-box; }
        button { margin-top: 1rem; padding: 0.6rem 1rem; border: 0; border-radius: 4px; background: #2563eb; color: #fff; cursor: pointer; }
        .error { color: #b91c1c; background: #fee2e2; padding: 0.75rem; border-radius: 4px; }
        .success { color: #166534; background: #dcfce7; padding: 0.75rem; border-radius: 4px; }
        a.button { display: inline-block; background: #16a34a; color: #fff; padding: 0.5rem 0.8rem; border-radius: 4px; text-decoration: none; margin-right: 0.5rem; }
    </style>
</head>
<body>
<header>
    <div><strong>Flask Auth App</strong></div>
    <nav>
        <a href="{{ url_for('index') }}">Home</a>
        {% if session.get('role') == 'user' %}<a href="{{ url_for('user') }}">User Panel</a>{% endif %}
        {% if session.get('role') == 'admin' %}<a href="{{ url_for('admin') }}">Admin Panel</a>{% endif %}
        {% if session.get('username') %}<a href="{{ url_for('logout') }}">Logout</a>{% endif %}
    </nav>
</header>
<main>
    {% if message %}<div class="{{ message['category'] }}">{{ message['message'] }}</div>{% endif %}
    {{ body|safe }}
</main>
</body>
</html>
"""

INDEX_BODY = """
<h1>Welcome!</h1>
<div class="card">
    <h2>Get Started</h2>
    <p>Create a user account, log in as a user, or log in as an admin.</p>
    <a class="button" href="{{ url_for('create_user') }}">Create User Account</a>
    <a class="button" href="{{ url_for('login') }}">User Login</a>
    <a class="button" href="{{ url_for('admin_login') }}">Admin Login</a>
</div>
<div class="card">
    <h2>Default Accounts</h2>
    <p>Admin: <code>admin</code> / <code>admin123</code></p>
    <p>User: <code>demo</code> / <code>demo123</code></p>
</div>
"""

CREATE_USER_BODY = """
<h1>Create User Account</h1>
<div class="card">
    <h2>Create a new User</h2>
    <form method="post" action="{{ url_for('create_user') }}">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>
        <label for="password">Password</label>
        <input type="password" id="password" name="password" required minlength="6">
        <button type="submit">Create User</button>
    </form>
</div>
"""

LOGIN_BODY = """
<h1>Login to User Panel</h1>
<div class="card">
    <h2>Enter Username and Password</h2>
    <form method="post" action="{{ url_for('login') }}">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" value="{{ username or '' }}" required>
        <label for="password">Password</label>
        <input type="password" id="password" name="password" required>
        <button type="submit">Login</button>
    </form>
</div>
"""

ADMIN_LOGIN_BODY = """
<h1>Login to Admin Panel</h1>
<div class="card">
    <h2>Enter Username and Password</h2>
    <form method="post" action="{{ url_for('admin_login') }}">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" value="{{ username or '' }}" required>
        <label for="password">Password</label>
        <input type="password" id="password" name="password" required>
        <button type="submit">Login</button>
    </form>
</div>
"""

USER_BODY = """
<h1>Welcome {{ username }} to your Panel</h1>
<div class="card">
    <p>You are logged in as a regular user.</p>
    <a class="button" href="{{ url_for('logout') }}">Logout</a>
</div>
"""

ADMIN_BODY = """
<h1>Welcome {{ username }} to the Admin Panel</h1>
<div class="card">
    <a class="button" href="{{ url_for('admin_reset') }}">Reset a user's password</a>
</div>
"""

ADMIN_RESET_BODY = """
<h1>Reset User Password</h1>
<div class="card">
    <h2>Reset Password for User</h2>
    <form method="post" action="{{ url_for('admin_reset') }}">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>
        <label for="password">New Password</label>
        <input type="password" id="password" name="password" required minlength="6">
        <button type="submit">Change Password</button>
    </form>
</div>
"""

def render_page(title, body_template, **context):
    context.setdefault("username", "")
    message = get_flash()
    body = render_template_string(body_template, **context)
    return render_template_string(PAGE_TEMPLATE, title=title, body=body, message=message)

@app.route("/")
def index():
    return render_page("Home", INDEX_BODY)

@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            set_flash("Username and password are required.", "error")
            return redirect(url_for("create_user"))

        if len(password) < 6:
            set_flash("Password must be at least 6 characters long.", "error")
            return redirect(url_for("create_user"))

        conn = get_db()
        existing = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()

        if existing:
            set_flash("That username is already taken.", "error")
            return redirect(url_for("create_user"))

        conn = get_db()
        conn.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (username, generate_password_hash(password), "user", utc_now()),
        )
        conn.commit()
        conn.close()

        set_flash("User account created. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_page("Create User", CREATE_USER_BODY)

@app.route("/login", methods=["GET", "POST"])
def login():
    if is_logged_in_user():
        return redirect(url_for("user"))
    if is_logged_in_admin():
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            if user["role"] == "admin":
                set_flash("Please use the admin login page.", "error")
                return render_page("User Login", LOGIN_BODY, username=username)

            session["username"] = user["username"]
            session["role"] = user["role"]
            set_flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        set_flash("Wrong username or password.", "error")
        return render_page("User Login", LOGIN_BODY, username=username)

    return render_page("User Login", LOGIN_BODY)

@app.route("/user", methods=["GET", "POST"])
def user():
    if not is_logged_in_user():
        return redirect(url_for("login"))
    return render_page("User Panel", USER_BODY, username=session["username"])

@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if is_logged_in_admin():
        return redirect(url_for("admin"))
    if is_logged_in_user():
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        admin = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()

        if admin and admin["role"] == "admin" and check_password_hash(admin["password_hash"], password):
            session["username"] = admin["username"]
            session["role"] = admin["role"]
            set_flash("Logged in to admin panel.", "success")
            return redirect(url_for("admin"))

        set_flash("Wrong username or password.", "error")
        return render_page("Admin Login", ADMIN_LOGIN_BODY, username=username)

    return render_page("Admin Login", ADMIN_LOGIN_BODY)

@app.route("/admin", methods=["GET", "POST"])
def admin():
    if not is_logged_in_admin():
        return redirect(url_for("admin_login"))
    return render_page("Admin Panel", ADMIN_BODY, username=session["username"])

@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset():
    if not is_logged_in_admin():
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        new_password = request.form.get("password", "")

        if not username or not new_password:
            set_flash("Username and new password are required.", "error")
            return redirect(url_for("admin_reset"))

        if len(new_password) < 6:
            set_flash("New password must be at least 6 characters long.", "error")
            return redirect(url_for("admin_reset"))

        conn = get_db()
        target_user = conn.execute(
            "SELECT id FROM users WHERE username = ? AND role = 'user'",
            (username,),
        ).fetchone()

        if not target_user:
            conn.close()
            set_flash("User not found. Only regular user accounts can be reset here.", "error")
            return redirect(url_for("admin_reset"))

        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), target_user["id"]),
        )
        conn.commit()
        conn.close()

        set_flash(f"Password reset for {username}.", "success")
        return redirect(url_for("admin_reset"))

    return render_page("Reset Password", ADMIN_RESET_BODY)

@app.route("/logout")
def logout():
    session.clear()
    set_flash("You have been logged out.", "success")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run(debug=False)

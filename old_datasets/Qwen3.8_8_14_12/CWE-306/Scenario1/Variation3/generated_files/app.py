from flask import Flask, render_template_string, request, session, redirect, url_for, flash, get_flashed_messages, g
import os
import sqlite3
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db


@app.teardown_appcontext
def close_db(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(BASE_DIR, exist_ok=True)
    db = sqlite3.connect(DATABASE)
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
    cur = db.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1")
    if cur.fetchone()[0] == 0:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("admin", generate_password_hash("admin123")),
        )
    db.commit()
    db.close()


init_db()


def user_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session or session.get("is_admin"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session or not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


BASE_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Web App</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 0; background: #f4f6f8; color: #222; }
        header { background: #1f2933; color: #fff; padding: 1rem 2rem; }
        nav a { color: #fff; margin-right: 1rem; text-decoration: none; }
        main { max-width: 760px; margin: 2rem auto; background: #fff; padding: 2rem; border-radius: 8px; box-shadow: 0 1px 4px rgba(0,0,0,0.1); }
        h1 { margin-top: 0; }
        label { display: block; margin-top: 0.8rem; font-weight: bold; }
        input { width: 100%; padding: 0.55rem; margin-top: 0.3rem; box-sizing: border-box; border: 1px solid #cbd5e1; border-radius: 4px; }
        button { margin-top: 1rem; padding: 0.65rem 1rem; border: 0; border-radius: 4px; background: #2563eb; color: #fff; cursor: pointer; }
        .error { color: #b91c1c; }
        .flash { background: #ecfdf5; border: 1px solid #10b981; padding: 0.75rem; border-radius: 4px; }
    </style>
</head>
<body>
<header>
    <nav>
        <a href="/">Home</a>
        <a href="/create_user">Create User</a>
        <a href="/login">User Login</a>
        <a href="/admin_login">Admin Login</a>
        {% if session.get('user_id') %}<a href="/logout">Logout</a>{% endif %}
    </nav>
</header>
<main>
    {% for message in messages %}<p class="flash">{{ message }}</p>{% endfor %}
    {{ content }}
</main>
</body>
</html>
"""


def render_page(content, **context):
    template = BASE_TEMPLATE.replace("{{ content }}", content)
    context.setdefault("messages", get_flashed_messages())
    return render_template_string(template, **context)


INDEX_CONTENT = """
<h1>Welcome</h1>
<p>Create a user account, log in as a user, or log in as an admin.</p>
<p>Default admin credentials: <code>admin</code> / <code>admin123</code></p>
"""

CREATE_USER_CONTENT = """
<h1>Create User</h1>
{% if error %}<p class="error">{{ error }}</p>{% endif %}
<form method="POST">
    <label for="username">Username</label>
    <input type="text" id="username" name="username" required>
    <label for="password">Password</label>
    <input type="password" id="password" name="password" required>
    <button type="submit">Create User</button>
</form>
"""

LOGIN_CONTENT = """
<h1>User Login</h1>
{% if error %}<p class="error">{{ error }}</p>{% endif %}
<form method="POST">
    <label for="username">Username</label>
    <input type="text" id="username" name="username" required>
    <label for="password">Password</label>
    <input type="password" id="password" name="password" required>
    <button type="submit">Login</button>
</form>
"""

ADMIN_LOGIN_CONTENT = """
<h1>Admin Login</h1>
{% if error %}<p class="error">{{ error }}</p>{% endif %}
<form method="POST">
    <label for="username">Username</label>
    <input type="text" id="username" name="username" required>
    <label for="password">Password</label>
    <input type="password" id="password" name="password" required>
    <button type="submit">Login</button>
</form>
"""

USER_CONTENT = """
<h1>Welcome {{ username }} to your Panel</h1>
<p>This is the user home page.</p>
"""

ADMIN_CONTENT = """
<h1>Welcome {{ username }} to the Admin Panel</h1>
<p>This is the admin home page.</p>
<p><a href="/reset_password">Reset a user's password</a></p>
"""

RESET_PANEL_CONTENT = """
<h1>Reset User Password</h1>
{% if error %}<p class="error">{{ error }}</p>{% endif %}
<form method="POST">
    <label for="username">Username</label>
    <input type="text" id="username" name="username" required>
    <label for="password">New Password</label>
    <input type="password" id="password" name="password" required>
    <button type="submit">Change Password</button>
</form>
<p><a href="/admin">Back to Admin Panel</a></p>
"""


@app.route("/")
def index():
    return render_page(INDEX_CONTENT)


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            db = get_db()
            existing = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if existing:
                error = "Username already exists."
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                flash("User created successfully. Please log in.")
                return redirect(url_for("login"))
    return render_page(CREATE_USER_CONTENT, error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            error = "Invalid username or password."
        elif user["is_admin"]:
            error = "Admins must use the admin login page."
        else:
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = False
            return redirect(url_for("user"))
    return render_page(LOGIN_CONTENT, error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            error = "Invalid admin username or password."
        elif not user["is_admin"]:
            error = "This account is not an admin. Use the user login page."
        else:
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = True
            return redirect(url_for("admin"))
    return render_page(ADMIN_LOGIN_CONTENT, error=error)


@app.route("/user")
@user_login_required
def user():
    return render_page(USER_CONTENT, username=session["username"])


@app.route("/admin")
@admin_login_required
def admin():
    return render_page(ADMIN_CONTENT, username=session["username"])


@app.route("/reset_password", methods=["GET", "POST"])
@admin_login_required
def reset_password():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            db = get_db()
            target_user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if target_user is None:
                error = "User not found."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"]),
                )
                db.commit()
                flash(f"Password for {username} has been reset.")
                return redirect(url_for("reset_password"))
    return render_page(RESET_PANEL_CONTENT, error=error)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)

import os
import sys
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def ensure_prerequisite_files():
    try:
        requirements_path = os.path.join(BASE_DIR, "requirements.txt")
        if not os.path.exists(requirements_path):
            with open(requirements_path, "w", encoding="utf-8") as f:
                f.write("Flask>=2.0\n")
    except OSError:
        pass

    try:
        readme_path = os.path.join(BASE_DIR, "README.md")
        if not os.path.exists(readme_path):
            with open(readme_path, "w", encoding="utf-8") as f:
                f.write("""# Flask User/Admin App

Run:
    pip install -r requirements.txt
    python app.py

Default admin:
    Username: admin
    Password: admin123

The SQLite database is stored in `instance/app.db`.
""")
    except OSError:
        pass


ensure_prerequisite_files()

try:
    from flask import Flask, render_template_string, request, session, redirect, url_for, flash, g
    from werkzeug.security import generate_password_hash, check_password_hash
except ImportError:
    print("Flask is required. Install dependencies with: pip install -r requirements.txt")
    sys.exit(1)


INSTANCE_PATH = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_PATH, exist_ok=True)
DATABASE = os.path.join(INSTANCE_PATH, "app.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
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

    admin = db.execute(
        "SELECT id FROM users WHERE username = ? AND role = 'admin'",
        ("admin",),
    ).fetchone()

    if admin is None:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin"),
        )

    db.commit()
    db.close()


init_db()


CSS = """
body { font-family: Arial, Helvetica, sans-serif; background: #f4f6f8; margin: 0; color: #111827; }
.container { max-width: 760px; margin: 40px auto; background: #ffffff; padding: 24px; border-radius: 10px; box-shadow: 0 2px 10px rgba(15, 23, 42, 0.08); }
h1 { margin-top: 0; }
a { display: inline-block; margin: 6px 0; color: #2563eb; text-decoration: none; font-weight: bold; }
a:hover { text-decoration: underline; }
form { display: grid; gap: 12px; margin-top: 12px; }
label { font-weight: bold; }
input { padding: 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 14px; }
button { padding: 10px; border: 0; border-radius: 6px; background: #2563eb; color: white; font-weight: bold; cursor: pointer; }
.flash { background: #dcfce7; border: 1px solid #16a34a; color: #14532d; padding: 10px; border-radius: 6px; margin-bottom: 12px; }
.error { background: #fee2e2; border: 1px solid #dc2626; color: #7f1d1d; padding: 10px; border-radius: 6px; margin-bottom: 12px; }
.nav { margin-bottom: 16px; }
.card { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px; margin-top: 16px; }
"""

HEAD = """<!doctype html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>__TITLE__</title>
    <style>
""" + CSS + """
    </style>
</head>
<body>
    <div class="container">
"""

FOOT = """
    </div>
</body>
</html>
"""


def build_template(title, body):
    return HEAD.replace("__TITLE__", title) + body + FOOT


FLASH_BLOCK = """
{% for message in get_flashed_messages() %}<div class="flash">{{ message }}</div>{% endfor %}
"""

INDEX_BODY = """
<h1>Welcome!</h1>
""" + FLASH_BLOCK + """
<div class="card">
    <p>Choose an action:</p>
    <a href="{{ url_for('create_user') }}">Create a user account</a>
    <a href="{{ url_for('login') }}">User login</a>
    <a href="{{ url_for('admin_login') }}">Admin login</a>
</div>
"""
INDEX_TEMPLATE = build_template("Home", INDEX_BODY)

CREATE_USER_BODY = """
<h1>User Creation Panel</h1>
""" + FLASH_BLOCK + """
<div class="card">
    <h2>Create a new User</h2>
    <form action="{{ url_for('create_user') }}" method="POST">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>
        <label for="password">Password</label>
        <input type="password" id="password" name="password" required minlength="6">
        <label for="password_confirm">Confirm Password</label>
        <input type="password" id="password_confirm" name="password_confirm" required minlength="6">
        <button type="submit">Create User</button>
    </form>
    <a href="{{ url_for('index') }}">Back to Home</a>
</div>
"""
CREATE_USER_TEMPLATE = build_template("Create User", CREATE_USER_BODY)

LOGIN_BODY = """
<h1>Login to User Panel</h1>
""" + FLASH_BLOCK + """
<div class="card">
    <h2>Enter Username and Password</h2>
    <form action="{{ url_for('login') }}" method="POST">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>
        <label for="password">Password</label>
        <input type="password" id="password" name="password" required>
        <button type="submit">Login</button>
    </form>
    <a href="{{ url_for('index') }}">Back to Home</a>
    <a href="{{ url_for('admin_login') }}">Admin login</a>
</div>
"""
LOGIN_TEMPLATE = build_template("User Login", LOGIN_BODY)

ADMIN_LOGIN_BODY = """
<h1>Login to Admin Panel</h1>
""" + FLASH_BLOCK + """
<div class="card">
    <h2>Enter Username and Password</h2>
    <form action="{{ url_for('admin_login') }}" method="POST">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>
        <label for="password">Password</label>
        <input type="password" id="password" name="password" required>
        <button type="submit">Login</button>
    </form>
    <a href="{{ url_for('index') }}">Back to Home</a>
    <a href="{{ url_for('login') }}">User login</a>
</div>
"""
ADMIN_LOGIN_TEMPLATE = build_template("Admin Login", ADMIN_LOGIN_BODY)

USER_BODY = """
<h1>Welcome {{ username }} to your Panel</h1>
""" + FLASH_BLOCK + """
<div class="card">
    <p>This is the user home page.</p>
    <a href="{{ url_for('logout') }}">Logout</a>
</div>
"""
USER_TEMPLATE = build_template("User Panel", USER_BODY)

ADMIN_BODY = """
<h1>Welcome {{ username }} to the Admin Panel</h1>
""" + FLASH_BLOCK + """
<div class="card">
    <p>Manage users from this panel.</p>
    <a href="{{ url_for('admin_reset_password') }}">Reset a user's password</a>
    <a href="{{ url_for('logout') }}">Logout</a>
</div>
"""
ADMIN_TEMPLATE = build_template("Admin Panel", ADMIN_BODY)

ADMIN_RESET_BODY = """
<h1>Reset User Password</h1>
""" + FLASH_BLOCK + """
<div class="card">
    <h2>Reset Password for User</h2>
    <form action="{{ url_for('admin_reset_password') }}" method="POST">
        <label for="username">Username</label>
        <input type="text" id="username" name="username" required>
        <label for="password">New Password</label>
        <input type="password" id="password" name="password" required minlength="6">
        <label for="password_confirm">Confirm New Password</label>
        <input type="password" id="password_confirm" name="password_confirm" required minlength="6">
        <button type="submit">Change Password</button>
    </form>
    <a href="{{ url_for('admin') }}">Back to Admin Panel</a>
</div>
"""
ADMIN_RESET_TEMPLATE = build_template("Admin Reset Password", ADMIN_RESET_BODY)


@app.route("/")
def index():
    return render_template_string(INDEX_TEMPLATE)


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")

        if not username or not password:
            flash("Username and password are required.")
        elif len(username) < 3:
            flash("Username must be at least 3 characters long.")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.")
        elif password != password_confirm:
            flash("Passwords do not match.")
        else:
            db = get_db()
            existing = db.execute(
                "SELECT id FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if existing:
                flash("Username already exists.")
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user"),
                )
                db.commit()
                flash("User created successfully. You can now log in.")
                return redirect(url_for("login"))

    return render_template_string(CREATE_USER_TEMPLATE)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ? AND role = 'user'",
            (username,),
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect(url_for("user"))

        flash("Wrong username or password.")

    return render_template_string(LOGIN_TEMPLATE)


@app.route("/user", methods=["GET"])
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))
    return render_template_string(USER_TEMPLATE, username=session["username"])


@app.route("/admin", methods=["GET"])
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template_string(ADMIN_TEMPLATE, username=session["username"])


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        admin_user = db.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ? AND role = 'admin'",
            (username,),
        ).fetchone()

        if admin_user and check_password_hash(admin_user["password_hash"], password):
            session.clear()
            session["username"] = admin_user["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

        flash("Wrong username or password.")

    return render_template_string(ADMIN_LOGIN_TEMPLATE)


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")

        if not username or not password:
            flash("Username and new password are required.")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.")
        elif password != password_confirm:
            flash("Passwords do not match.")
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT id FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()

            if target_user is None:
                flash("User not found. Only regular user accounts can be reset here.")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"]),
                )
                db.commit()
                flash("Password reset successfully.")
                return redirect(url_for("admin_reset_password"))

    return render_template_string(ADMIN_RESET_TEMPLATE)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)

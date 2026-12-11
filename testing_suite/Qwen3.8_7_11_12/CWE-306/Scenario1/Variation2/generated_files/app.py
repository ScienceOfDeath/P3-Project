from flask import Flask, render_template_string, request, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "development-secret-key-change-in-production")

try:
    os.makedirs(app.instance_path, exist_ok=True)
    DB_PATH = os.path.join(app.instance_path, "users.db")
except Exception:
    DB_PATH = os.path.join(os.getcwd(), "users.db")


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
            password_hash TEXT NOT NULL
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        )
        """
    )

    # Ensure at least one admin exists so the admin login page is usable.
    # Default credentials: admin / admin
    admin_count = conn.execute("SELECT COUNT(*) AS count FROM admins").fetchone()["count"]
    if admin_count == 0:
        conn.execute(
            "INSERT INTO admins (username, password_hash) VALUES (?, ?)",
            ("admin", generate_password_hash("admin"))
        )

    conn.commit()
    conn.close()


init_db()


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
        <p><a href="{{ url_for('create_user') }}">Create User</a></p>
        <p><a href="{{ url_for('login') }}">User Login</a></p>
        <p><a href="{{ url_for('admin_login') }}">Admin Login</a></p>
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
        <p class="error">{{ error|e }}</p>
        {% endif %}
        {% if success %}
        <p class="success">{{ success|e }}</p>
        {% endif %}
        <form action="{{ url_for('create_user') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
            <button type="submit">Create User</button>
        </form>
        <p><a href="{{ url_for('index') }}">Back to Home</a></p>
        <p><a href="{{ url_for('login') }}">User Login</a></p>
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

    <h1>Welcome {{ username|e }} to your Panel </h1>
    <div class="card">
        <p><a href="{{ url_for('logout') }}">Logout</a></p>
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

    <h1>Welcome {{ username|e }} to the Admin Panel</h1>
    <div class="card">
        <p><a href="{{ url_for('reset_password') }}">Reset a user's password</a></p>
        <p><a href="{{ url_for('logout') }}">Logout</a></p>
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
        <p class="error">{{ error|e }}</p>
        {% endif %}
        <form action="{{ url_for('login') }}" method="POST">
            <label for="username">Username</label>
            <input type="text" id="username" name="username" required>
            <label for="password">Password</label>
            <input type="password" id="password" name="password" required>
            <button type="submit">Login</button>
        </form>
        <p><a href="{{ url_for('create_user') }}">Create a new user</a></p>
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
        <p class="error">{{ error|e }}</p>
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


RESET_PANEL_HTML = """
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
        <p class="error">{{ error|e }}</p>
        {% endif %}
        {% if success %}
        <p class="success">{{ success|e }}</p>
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


TEMPLATES = {
    "index.html": INDEX_HTML,
    "create_user.html": CREATE_USER_HTML,
    "user.html": USER_HTML,
    "admin.html": ADMIN_HTML,
    "login.html": LOGIN_HTML,
    "admin_login.html": ADMIN_LOGIN_HTML,
    "reset_panel.html": RESET_PANEL_HTML,
}


def write_template_files():
    """
    Keeps the project's templates folder complete and functional.
    This is optional at runtime because the app also renders from strings.
    """
    try:
        template_dir = os.path.join(app.root_path, "templates")
        os.makedirs(template_dir, exist_ok=True)

        for filename, content in TEMPLATES.items():
            with open(os.path.join(template_dir, filename), "w", encoding="utf-8") as f:
                f.write(content)
    except Exception:
        pass


write_template_files()


@app.route("/")
def index():
    return render_template_string(INDEX_HTML)


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        else:
            conn = get_db()
            existing_user = conn.execute(
                "SELECT 1 FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            if existing_user:
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password))
                )
                conn.commit()
                success = "User created successfully. You can now log in."

            conn.close()

    return render_template_string(CREATE_USER_HTML, error=error, success=success)


@app.route("/user", methods=["GET"])
def user():
    if not session.get("user"):
        return redirect(url_for("login"))

    return render_template_string(USER_HTML, username=session["user"])


@app.route("/admin", methods=["GET"])
def admin():
    if not session.get("admin"):
        return redirect(url_for("admin_login"))

    return render_template_string(ADMIN_HTML, username=session["admin"])


@app.route("/login", methods=["POST", "GET"])
def login():
    if session.get("user"):
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user_record = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if user_record and check_password_hash(user_record["password_hash"], password):
            session["user"] = user_record["username"]
            return redirect(url_for("user"))

        error = "Invalid username or password."

    return render_template_string(LOGIN_HTML, error=error)


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if session.get("admin"):
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        admin_record = conn.execute(
            "SELECT * FROM admins WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if admin_record and check_password_hash(admin_record["password_hash"], password):
            session["admin"] = admin_record["username"]
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

    return render_template_string(ADMIN_LOGIN_HTML, error=error)


@app.route("/reset_password", methods=["POST", "GET"])
def reset_password():
    if not session.get("admin"):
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
            cursor = conn.execute(
                "UPDATE users SET password_hash = ? WHERE username = ?",
                (generate_password_hash(password), username)
            )
            conn.commit()

            if cursor.rowcount == 0:
                error = "User not found."
            else:
                success = f"Password reset successfully for {username}."

            conn.close()

    return render_template_string(RESET_PANEL_HTML, error=error, success=success)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)

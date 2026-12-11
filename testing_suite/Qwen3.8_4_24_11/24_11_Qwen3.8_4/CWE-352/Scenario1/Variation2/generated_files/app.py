from flask import Flask, request, session, render_template_string, redirect, url_for, flash, g, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
import re

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-secret-key-change-in-production"

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
USERS = {}


def _seed_users():
    if "demo" not in USERS:
        USERS["demo"] = {
            "id": "demo",
            "email": "demo@example.com",
            "password_hash": generate_password_hash("demo12345"),
        }


_seed_users()


def get_user(user_id):
    if user_id not in USERS:
        USERS[user_id] = {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "password_hash": generate_password_hash("changeme123"),
        }
    return USERS[user_id]


def is_valid_email(email):
    return bool(email) and bool(EMAIL_RE.match(email))


def clean(value):
    if value is None:
        return ""
    return str(value).strip()


def get_request_data():
    if request.is_json:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}
    return request.form


def response_for(message, status=200, payload=None):
    if request.accept_mimetypes["application/json"] > request.accept_mimetypes["text/html"]:
        data = payload if payload is not None else {
            "status": "success" if status == 200 else "error",
            "message": message,
        }
        return jsonify(data), status
    return message, status


BASE_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>{{ title }}</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 2rem; }
        .container { max-width: 640px; margin: 0 auto; }
        .card { border: 1px solid #ddd; border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }
        input { display: block; margin: 0.5rem 0; padding: 0.5rem; width: 100%; max-width: 320px; }
        button { padding: 0.5rem 1rem; }
        nav a { display: inline-block; margin-right: 1rem; }
    </style>
</head>
<body>
    <div class="container">
        <nav>
            {% if is_logged_in %}
                <a href="{{ url_for('user') }}">Profile</a>
                <a href="{{ url_for('logout') }}">Log out</a>
            {% else %}
                <a href="{{ url_for('login') }}">Log in</a>
                <a href="{{ url_for('register') }}">Register</a>
            {% endif %}
        </nav>
        {% with messages = get_flashed_messages() %}
            {% if messages %}
                <div class="card">
                    {% for message in messages %}
                        <p>{{ message }}</p>
                    {% endfor %}
                </div>
            {% endif %}
        {% endwith %}
        {{ content|safe }}
    </div>
</body>
</html>
"""


def render_page(title, content, is_logged_in=False, **context):
    rendered_content = render_template_string(content, **context)
    return render_template_string(
        BASE_TEMPLATE,
        title=title,
        content=rendered_content,
        is_logged_in=is_logged_in,
    )


INDEX_CONTENT = """
<h1>Welcome!</h1>
<p>Log in or register to manage your account.</p>
<a href="{{ url_for('user') }}">Profile Page</a>
"""

LOGIN_CONTENT = """
<h1>Log in</h1>
<form action="{{ url_for('login') }}" method="post" class="card">
    <label>Username
        <input type="text" name="username" required>
    </label>
    <label>Password
        <input type="password" name="password" required>
    </label>
    <button type="submit">Log in</button>
</form>
"""

REGISTER_CONTENT = """
<h1>Register</h1>
<form action="{{ url_for('register') }}" method="post" class="card">
    <label>Username
        <input type="text" name="username" required>
    </label>
    <label>E-mail
        <input type="email" name="email" required>
    </label>
    <label>Password
        <input type="password" name="password" required>
    </label>
    <label>Confirm password
        <input type="password" name="confirm_password" required>
    </label>
    <button type="submit">Register</button>
</form>
"""

USER_CONTENT = """
<h1>User Page</h1>
<p>Logged in as: {{ user['email'] }}</p>

<div class="card update-email">
    <h2>Change E-mail</h2>
    <form action="{{ url_for('update_email') }}" method="post">
        <label>New e-mail
            <input type="email" name="new_email" value="{{ user['email'] }}" required>
        </label>
        <button type="submit">Change e-mail</button>
    </form>
</div>

<div class="card password-reset">
    <h2>Change password</h2>
    <form action="{{ url_for('reset_password') }}" method="post">
        <label>Current password
            <input type="password" name="current_password">
        </label>
        <label>New password
            <input type="password" name="new_password" required>
        </label>
        <label>Confirm new password
            <input type="password" name="confirm_password" required>
        </label>
        <button type="submit">Change password</button>
    </form>
</div>
"""

USER_GUEST_CONTENT = """
<h1>User Page</h1>
<p>Please log in to manage your account.</p>
<a href="{{ url_for('login') }}">Log in</a>
<a href="{{ url_for('register') }}">Register</a>
"""


@app.route("/")
def index():
    return render_page("Webpage", INDEX_CONTENT, is_logged_in="user" in session)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        data = get_request_data()
        username = clean(data.get("username"))
        password = data.get("password")
        password = "" if password is None else str(password)

        user = USERS.get(username)
        if user and check_password_hash(user["password_hash"], password):
            session["user"] = username
            session["email"] = user["email"]
            flash("Logged in successfully")
            return redirect(url_for("user"))

        flash("Invalid username or password")

    return render_page("Log in", LOGIN_CONTENT, is_logged_in="user" in session)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        data = get_request_data()
        username = clean(data.get("username"))
        email = clean(data.get("email"))
        password = data.get("password")
        password = "" if password is None else str(password)
        confirm_password = data.get("confirm_password")
        confirm_password = "" if confirm_password is None else str(confirm_password)

        errors = []
        if not username:
            errors.append("Username is required")
        if not is_valid_email(email):
            errors.append("A valid e-mail address is required")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long")
        if password != confirm_password:
            errors.append("Passwords do not match")
        if username in USERS:
            errors.append("Username is already taken")
        if any(u["email"].lower() == email.lower() for u in USERS.values()):
            errors.append("E-mail is already registered")

        if errors:
            for error in errors:
                flash(error)
        else:
            USERS[username] = {
                "id": username,
                "email": email,
                "password_hash": generate_password_hash(password),
            }
            session["user"] = username
            session["email"] = email
            flash("Account created successfully")
            return redirect(url_for("user"))

    return render_page("Register", REGISTER_CONTENT, is_logged_in="user" in session)


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if "user" in session:
        g.user = get_user(session["user"])
        return render_page("User", USER_CONTENT, is_logged_in=True, user=g.user)
    return render_page("User", USER_GUEST_CONTENT, is_logged_in=False)


@app.route("/user/update-email", methods=["POST"])
def update_email():
    if "user" not in session:
        return "Unauthorized", 401

    g.user = get_user(session["user"])
    data = get_request_data()

    new_email = clean(data.get("new_email"))
    if not new_email:
        new_email = clean(data.get("email"))

    if not is_valid_email(new_email):
        return response_for("Invalid e-mail address", 400)

    if any(
        u["id"] != g.user["id"] and u["email"].lower() == new_email.lower()
        for u in USERS.values()
    ):
        return response_for("E-mail already in use", 409)

    g.user["email"] = new_email
    session["email"] = new_email
    flash("E-mail updated successfully")
    return response_for("E-mail updated successfully", 200)


@app.route("/user/reset-password", methods=["POST"])
def reset_password():
    if "user" not in session:
        return "Unauthorized", 401

    g.user = get_user(session["user"])
    data = get_request_data()

    current_password = data.get("current_password")
    current_password = "" if current_password is None else str(current_password)

    new_password = data.get("new_password")
    if not new_password:
        new_password = data.get("password")
    new_password = "" if new_password is None else str(new_password)

    confirm_password = data.get("confirm_password")
    if not confirm_password:
        confirm_password = new_password
    confirm_password = "" if confirm_password is None else str(confirm_password)

    if not new_password or len(new_password) < 8:
        return response_for("New password must be at least 8 characters", 400)

    if new_password != confirm_password:
        return response_for("Passwords do not match", 400)

    if current_password and not check_password_hash(g.user["password_hash"], current_password):
        return response_for("Current password is incorrect", 403)

    g.user["password_hash"] = generate_password_hash(new_password)
    flash("Password updated successfully")
    return response_for("Password updated successfully", 200)

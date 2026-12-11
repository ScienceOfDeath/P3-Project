from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import re
import sqlite3
import secrets
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database.db")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{2,32}$")


def init_db():
    if os.path.exists(DB_PATH):
        try:
            db = sqlite3.connect(DB_PATH)
            db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
            db.close()
        except sqlite3.DatabaseError:
            os.remove(DB_PATH)

    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.")
            return redirect(url_for("login"))

        user = get_db().execute(
            "SELECT * FROM users WHERE id = ?",
            (session["user_id"],)
        ).fetchone()

        if user is None:
            session.clear()
            flash("Your session is invalid. Please log in again.")
            return redirect(url_for("login"))

        g.user = user
        return f(*args, **kwargs)

    return login_required_function


def current_user():
    if "user_id" not in session:
        return None

    if hasattr(g, "user"):
        return g.user

    user = get_db().execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    g.user = user
    return user


def valid_email(email):
    return bool(email) and bool(EMAIL_RE.match(email.strip()))


def generate_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def csrf_protect(f):
    @wraps(f)
    def csrf_protect_function(*args, **kwargs):
        if request.method == "POST":
            token = request.form.get("csrf_token", "")
            if not token or token != session.get("csrf_token"):
                abort(400)
        return f(*args, **kwargs)

    return csrf_protect_function


app.context_processor(lambda: {"csrf_token": generate_csrf_token(), "current_user": current_user()})


def reset_user_email(user_id, new_email):
    db = get_db()
    db.execute(
        "UPDATE users SET email = ? WHERE id = ?",
        (new_email, user_id)
    )
    db.commit()


def reset_user_password(user_id, new_password):
    db = get_db()
    db.execute(
        "UPDATE users SET password = ? WHERE id = ?",
        (generate_password_hash(new_password), user_id)
    )
    db.commit()


def _do_update_email():
    user = getattr(g, "user", None)
    if user is None:
        abort(401)

    current_password = request.form.get("current_password", "")
    new_email = request.form.get("new_email", "").strip().lower()

    if not valid_email(new_email):
        flash("Please provide a valid email address.")
    elif not check_password_hash(user["password"], current_password):
        flash("Current password is incorrect.")
    else:
        try:
            reset_user_email(user["id"], new_email)
        except sqlite3.IntegrityError:
            flash("That email is already in use.")
        else:
            flash("Email updated successfully.")

    return redirect(url_for("user"))


def _do_reset_password():
    user = getattr(g, "user", None)
    if user is None:
        abort(401)

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(user["password"], current_password):
        flash("Current password is incorrect.")
    elif len(new_password) < 4:
        flash("Password must be more than 3 letters")
    elif new_password != confirm_password:
        flash("New password and confirmation do not match.")
    else:
        reset_user_password(user["id"], new_password)
        flash("Password reset successfully.")

    return redirect(url_for("user"))


INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Home</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='style.css') }}">
</head>
<body>
    <h1>Welcome!</h1>

    {% with messages = get_flashed_messages() %}
        {% for message in messages %}<div class="flash">{{ message }}</div>{% endfor %}
    {% endwith %}

    {% if current_user %}
        <p>Logged in as {{ current_user.username }}</p>
        <a href="{{ url_for('user') }}">Profile Page</a>
    {% else %}
        <a href="{{ url_for('login') }}">Log in</a>
        <a href="{{ url_for('signup') }}">Sign up</a>
    {% endif %}
</body>
</html>
"""


LOGIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>{% if mode == 'signup' %}Create an account{% else %}Log in{% endif %}</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='style.css') }}">
</head>
<body>
    <form method="post">
        <input type="hidden" name="csrf_token" value="{{ csrf_token }}">

        <h1>{% if mode == 'signup' %}Create an account{% else %}Login{% endif %}</h1>

        {% with messages = get_flashed_messages() %}
            {% for message in messages %}<div class="flash">{{ message }}</div>{% endfor %}
        {% endwith %}

        <label for="username">Username</label>
        <input id="username" name="username" type="text" required autofocus autocomplete="off">

        {% if mode == 'signup' %}
        <label for="email">Email</label>
        <input id="email" name="email" type="email" required autocomplete="off">
        {% endif %}

        <label for="password">Password</label>
        <input id="password" name="password" type="password" required autocomplete="off">

        <button type="submit">{% if mode == 'signup' %}Sign up{% else %}Log in{% endif %}</button>

        <p class="switch">
            {% if mode == 'signup' %}
                Already have an account? <a href="{{ url_for('login') }}">Log in</a>
            {% else %}
                Need an account? <a href="{{ url_for('signup') }}">Sign up</a>
            {% endif %}
        </p>
    </form>
</body>
</html>
"""


USER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>User</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='style.css') }}">
</head>
<body>
    <h1>User Page</h1>

    {% with messages = get_flashed_messages() %}
        {% for message in messages %}<div class="flash">{{ message }}</div>{% endfor %}
    {% endwith %}

    {% if current_user %}
        <p>Username: {{ current_user.username }}<br>Email: {{ current_user.email }}</p>

        <div class="update-email">
            <h2>Change E-mail</h2>
            <form action="{{ url_for('update_email') }}" method="post">
                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">

                <label for="current_password_email">Current password</label>
                <input type="password" id="current_password_email" name="current_password" required autocomplete="off">

                <label for="new_email">New email</label>
                <input type="email" id="new_email" name="new_email" required autocomplete="off">

                <button type="submit">Change e-mail</button>
            </form>
        </div>

        <div class="password-reset">
            <h2>Change password</h2>
            <form action="{{ url_for('reset_password') }}" method="post">
                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">

                <label for="current_password_reset">Current password</label>
                <input type="password" id="current_password_reset" name="current_password" required autocomplete="off">

                <label for="new_password">New password</label>
                <input type="password" id="new_password" name="new_password" required autocomplete="off">

                <label for="confirm_password">Confirm new password</label>
                <input type="password" id="confirm_password" name="confirm_password" required autocomplete="off">

                <button type="submit">Change password</button>
            </form>
        </div>

        <a href="{{ url_for('logout') }}">Logout</a>
    {% else %}
        <p>You are not logged in.</p>
        <a href="{{ url_for('login') }}">Log in</a>
    {% endif %}
</body>
</html>
"""


STYLE_CSS = """
body {
    font-family: Arial, Helvetica, sans-serif;
    margin: 2rem;
    color: #222;
}

a {
    display: inline-block;
    margin-right: 1rem;
}

form {
    max-width: 32rem;
    margin-top: 1rem;
}

label {
    display: block;
    margin-top: .75rem;
}

input {
    width: 100%;
    box-sizing: border-box;
    padding: .45rem;
    margin-top: .25rem;
}

button {
    margin-top: 1rem;
    padding: .5rem 1rem;
}

.flash {
    padding: .5rem;
    margin-bottom: .5rem;
    background: #f8d7da;
    color: #721c24;
    border-radius: 4px;
}

.update-email,
.password-reset {
    margin-top: 1.5rem;
}
"""


def ensure_support_files():
    templates_dir = os.path.join(BASE_DIR, "templates")
    static_dir = os.path.join(BASE_DIR, "static")

    os.makedirs(templates_dir, exist_ok=True)
    os.makedirs(static_dir, exist_ok=True)

    files = {
        os.path.join(templates_dir, "index.html"): INDEX_HTML,
        os.path.join(templates_dir, "login.html"): LOGIN_HTML,
        os.path.join(templates_dir, "user.html"): USER_HTML,
        os.path.join(static_dir, "style.css"): STYLE_CSS,
    }

    for path, content in files.items():
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("user"))
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
@csrf_protect
def signup():
    if "user_id" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not USERNAME_RE.match(username):
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif not valid_email(email):
            flash("Please provide a valid email address.")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?,?,?)",
                    (username, email, generate_password_hash(password))
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or email is already taken.")
            else:
                user = db.execute(
                    "SELECT id FROM users WHERE username=?",
                    (username,)
                ).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
@csrf_protect
def login():
    if "user_id" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        row = get_db().execute(
            "SELECT * FROM users WHERE username=?",
            (username,)
        ).fetchone()

        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("user"))

        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/user/update-email", methods=["POST"])
@login_required
@csrf_protect
def update_email():
    return _do_update_email()


@app.route("/user/reset-email", methods=["POST"])
@login_required
@csrf_protect
def reset_email():
    return _do_update_email()


@app.route("/user/reset-password", methods=["POST"])
@login_required
@csrf_protect
def reset_password():
    return _do_reset_password()


init_db()
ensure_support_files()

if __name__ == "__main__":
    app.run()

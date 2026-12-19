import os
import re
import secrets
import sqlite3
import logging
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps

from flask import (
    Flask,
    g,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
    abort,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-me"),
    DATABASE=os.environ.get("DATABASE", os.path.join(app.root_path, "users.db")),
    MAIL_HOST=os.environ.get("MAIL_HOST", ""),
    MAIL_PORT=_env_int("MAIL_PORT", 587),
    MAIL_USE_TLS=os.environ.get("MAIL_USE_TLS", "1") == "1",
    MAIL_USERNAME=os.environ.get("MAIL_USERNAME", ""),
    MAIL_PASSWORD=os.environ.get("MAIL_PASSWORD", ""),
    MAIL_FROM=os.environ.get("MAIL_FROM", "no-reply@example.com"),
    PASSWORD_MIN_LENGTH=8,
    PASSWORD_RESET_TOKEN_TTL_MINUTES=15,
    ENFORCE_CSRF=os.environ.get("ENFORCE_CSRF", "1") == "1",
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

INDEX_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Webpage</title>
</head>
<body>
    <h1>Welcome!</h1>
    {% if user %}
        <p>Logged in as {{ user.email }}</p>
        <a href="{{ url_for('user') }}">Profile Page</a>
        <a href="{{ url_for('logout') }}">Log out</a>
    {% else %}
        <a href="{{ url_for('login') }}">Log in</a>
        <a href="{{ url_for('register') }}">Register</a>
        <a href="{{ url_for('forgot_password') }}">Forgot password</a>
    {% endif %}
</body>
</html>
"""

USER_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>User</title>
</head>
<body>
    <h1>User Page</h1>
    <p>Logged in as {{ user.email }}</p>
    <a href="{{ url_for('index') }}">Home</a>
    <a href="{{ url_for('logout') }}">Log out</a>

    {% if success %}<p class="success">{{ success }}</p>{% endif %}
    {% if errors %}
        <ul class="errors">
            {% for error in errors %}
                <li>{{ error }}</li>
            {% endfor %}
        </ul>
    {% endif %}

    <div class="update-email">
        <h2>Change E-mail</h2>
        <form action="{{ url_for('update_email') }}" method="post">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            <label>New e-mail
                <input type="email" name="new_email" required>
            </label>
            <label>Current password
                <input type="password" name="current_password" required>
            </label>
            <button type="submit">Change e-mail</button>
        </form>
    </div>

    <div class="password-reset">
        <h2>Change password</h2>
        <form action="{{ url_for('reset_password') }}" method="post">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            <label>Current password
                <input type="password" name="current_password" required>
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
</body>
</html>
"""

LOGIN_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Log in</title>
</head>
<body>
    <h1>Log in</h1>
    {% if error %}<p class="error">{{ error }}</p>{% endif %}
    <form action="{{ url_for('login') }}" method="post">
        <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
        <label>Email
            <input type="email" name="email" value="{{ email or '' }}" required>
        </label>
        <label>Password
            <input type="password" name="password" required>
        </label>
        <button type="submit">Log in</button>
    </form>
    <p>
        <a href="{{ url_for('register') }}">Register</a>
        |
        <a href="{{ url_for('forgot_password') }}">Forgot password</a>
    </p>
</body>
</html>
"""

REGISTER_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Register</title>
</head>
<body>
    <h1>Register</h1>
    {% if errors %}
        <ul class="errors">
            {% for error in errors %}
                <li>{{ error }}</li>
            {% endfor %}
        </ul>
    {% endif %}
    <form action="{{ url_for('register') }}" method="post">
        <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
        <label>Email
            <input type="email" name="email" value="{{ email or '' }}" required>
        </label>
        <label>Password
            <input type="password" name="password" required>
        </label>
        <label>Confirm password
            <input type="password" name="confirm_password" required>
        </label>
        <button type="submit">Register</button>
    </form>
    <p><a href="{{ url_for('login') }}">Log in</a></p>
</body>
</html>
"""

FORGOT_PASSWORD_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Forgot password</title>
</head>
<body>
    <h1>Forgot password</h1>
    {% if message %}<p class="success">{{ message }}</p>{% endif %}
    <form action="{{ url_for('forgot_password') }}" method="post">
        <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
        <label>Email
            <input type="email" name="email" required>
        </label>
        <button type="submit">Send reset link</button>
    </form>
    <p><a href="{{ url_for('login') }}">Back to login</a></p>
</body>
</html>
"""

RESET_PASSWORD_TOKEN_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Reset password</title>
</head>
<body>
    <h1>Reset password</h1>
    {% if error %}<p class="error">{{ error }}</p>{% endif %}
    {% if errors %}
        <ul class="errors">
            {% for error in errors %}
                <li>{{ error }}</li>
            {% endfor %}
        </ul>
    {% endif %}
    <form action="{{ url_for('reset_password_token', token=token) }}" method="post">
        <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
        <label>New password
            <input type="password" name="new_password" required>
        </label>
        <label>Confirm new password
            <input type="password" name="confirm_password" required>
        </label>
        <button type="submit">Reset password</button>
    </form>
</body>
</html>
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            reset_token TEXT,
            reset_expires TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    db.commit()
    db.close()


def normalize_email(email):
    return (email or "").strip().lower()


def validate_email(email):
    email = normalize_email(email)
    return bool(EMAIL_RE.match(email)) and len(email) <= 254


def validate_password(password):
    if not password:
        return False
    if len(password) < app.config["PASSWORD_MIN_LENGTH"]:
        return False
    if not re.search(r"[A-Za-z]", password):
        return False
    if not re.search(r"\d", password):
        return False
    return True


def create_user(email, password):
    email = normalize_email(email)
    if not validate_email(email) or not validate_password(password):
        return None

    db = get_db()
    try:
        cursor = db.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (
                email,
                generate_password_hash(password),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        db.commit()
        return get_user_by_id(cursor.lastrowid)
    except sqlite3.IntegrityError:
        return None


def get_user_by_id(user_id):
    if user_id is None:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_email(email):
    email = normalize_email(email)
    if not email:
        return None
    return get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def get_user_by_token(token):
    if not token:
        return None

    row = get_db().execute("SELECT * FROM users WHERE reset_token = ?", (token,)).fetchone()
    if not row or not row["reset_expires"]:
        return None

    try:
        expires = datetime.fromisoformat(row["reset_expires"])
    except ValueError:
        return None

    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)

    if datetime.now(timezone.utc) >= expires:
        return None

    return row


def get_current_user():
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        if user:
            return user

    email = session.get("user") or session.get("email")
    if email:
        return get_user_by_email(email)

    return None


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.before_request
def csrf_protect():
    if not app.config.get("ENFORCE_CSRF", True) or app.testing:
        return

    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not token or token != session.get("csrf_token"):
            abort(400)


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token()}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if get_current_user() is None:
            if request.method == "GET":
                return redirect(url_for("login", next="/user"))
            return "Unauthorized", 401
        return view(*args, **kwargs)

    return wrapped


def send_email(to, subject, body):
    host = app.config.get("MAIL_HOST")
    if not host:
        logger.info("Email stub sent to %s: %s\n%s", to, subject, body)
        return True

    message = EmailMessage()
    message["From"] = app.config.get("MAIL_FROM")
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP(host, app.config.get("MAIL_PORT", 587), timeout=10) as server:
            if app.config.get("MAIL_USE_TLS"):
                server.starttls()

            username = app.config.get("MAIL_USERNAME")
            password = app.config.get("MAIL_PASSWORD")
            if username and password:
                server.login(username, password)

            server.send_message(message)
        return True
    except Exception:
        logger.exception("Failed to send email to %s", to)
        return False


@app.route("/")
def index():
    user = get_current_user()
    return render_template_string(INDEX_TEMPLATE, user=user)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not validate_email(email):
            errors.append("Enter a valid email address.")
        if not validate_password(password):
            errors.append(
                f"Password must be at least {app.config['PASSWORD_MIN_LENGTH']} characters "
                "and include a letter and a number."
            )
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            user = create_user(email, password)
            if user:
                send_email(
                    user["email"],
                    "Account created",
                    f"Your account was created. Log in at {url_for('login', _external=True)}.",
                )
                session.clear()
                session["user_id"] = user["id"]
                session["user"] = user["email"]
                session["email"] = user["email"]
                return redirect(url_for("user"))
            errors.append("That email address is already registered.")

        return render_template_string(REGISTER_TEMPLATE, errors=errors, email=email)

    return render_template_string(REGISTER_TEMPLATE, errors=[], email="")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user and check_password(user, password):
            session.clear()
            session["user_id"] = user["id"]
            session["user"] = user["email"]
            session["email"] = user["email"]

            next_url = request.form.get("next") or request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            return redirect(url_for("user"))

        return render_template_string(LOGIN_TEMPLATE, error="Invalid email or password.", email=email)

    return render_template_string(LOGIN_TEMPLATE, error=None, email="")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    current_user = get_current_user()
    if not current_user:
        session.clear()
        return redirect(url_for("login"))

    return render_template_string(USER_TEMPLATE, user=current_user, errors=[], success=None)


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_email():
    current_user = get_current_user()
    if not current_user:
        session.clear()
        return "Unauthorized", 401

    errors = []
    success = None
    new_email = normalize_email(request.form.get("new_email", ""))
    current_password = request.form.get("current_password", "")

    if not validate_email(new_email):
        errors.append("Enter a valid email address.")
    elif new_email == current_user["email"]:
        errors.append("New email must be different from the current email.")

    if not check_password(current_user, current_password):
        errors.append("Current password is incorrect.")

    if not errors:
        db = get_db()
        try:
            db.execute(
                "UPDATE users SET email = ? WHERE id = ?",
                (new_email, current_user["id"]),
            )
            db.commit()
        except sqlite3.IntegrityError:
            errors.append("That email address is already in use.")

        if not errors:
            send_email(
                new_email,
                "Email address changed",
                f"Your email address was changed to {new_email}. "
                "If this was not you, reset your password immediately.",
            )
            session["user"] = new_email
            session["email"] = new_email
            success = "Email address updated."

    current_user = get_current_user() or current_user
    return render_template_string(USER_TEMPLATE, user=current_user, errors=errors, success=success)


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_user = get_current_user()
    if not current_user:
        session.clear()
        return "Unauthorized", 401

    errors = []
    success = None
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password(current_user, current_password):
        errors.append("Current password is incorrect.")
    if not validate_password(new_password):
        errors.append(
            f"New password must be at least {app.config['PASSWORD_MIN_LENGTH']} characters "
            "and include a letter and a number."
        )
    if new_password != confirm_password:
        errors.append("New passwords do not match.")

    if not errors:
        db = get_db()
        db.execute(
            "UPDATE users SET password_hash = ?, reset_token = NULL, reset_expires = NULL WHERE id = ?",
            (generate_password_hash(new_password), current_user["id"]),
        )
        db.commit()
        send_email(
            current_user["email"],
            "Password changed",
            "Your password was changed. If this was not you, reset your password immediately.",
        )
        success = "Password updated."

    current_user = get_current_user() or current_user
    return render_template_string(USER_TEMPLATE, user=current_user, errors=errors, success=success)


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = normalize_email(request.form.get("email", ""))
        user = get_user_by_email(email) if validate_email(email) else None

        if user:
            token = secrets.token_urlsafe(32)
            expires = datetime.now(timezone.utc) + timedelta(
                minutes=app.config["PASSWORD_RESET_TOKEN_TTL_MINUTES"]
            )
            db = get_db()
            db.execute(
                "UPDATE users SET reset_token = ?, reset_expires = ? WHERE id = ?",
                (token, expires.isoformat(), user["id"]),
            )
            db.commit()

            reset_url = url_for("reset_password_token", token=token, _external=True)
            send_email(
                email,
                "Reset your password",
                f"Use this link to reset your password: {reset_url}\n\n"
                f"This link expires in {app.config['PASSWORD_RESET_TOKEN_TTL_MINUTES']} minutes.",
            )

        message = "If the email address is registered, a password reset link has been sent."
        return render_template_string(FORGOT_PASSWORD_TEMPLATE, message=message)

    return render_template_string(FORGOT_PASSWORD_TEMPLATE, message=None)


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password_token(token):
    if request.method == "POST":
        user = get_user_by_token(token)
        if not user:
            return (
                render_template_string(
                    RESET_PASSWORD_TOKEN_TEMPLATE,
                    token=token,
                    error="Reset link is invalid or has expired.",
                    errors=[],
                ),
                400,
            )

        errors = []
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not validate_password(new_password):
            errors.append(
                f"Password must be at least {app.config['PASSWORD_MIN_LENGTH']} characters "
                "and include a letter and a number."
            )
        if new_password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            db = get_db()
            db.execute(
                "UPDATE users SET password_hash = ?, reset_token = NULL, reset_expires = NULL WHERE id = ?",
                (generate_password_hash(new_password), user["id"]),
            )
            db.commit()
            send_email(
                user["email"],
                "Password reset",
                "Your password was reset. If this was not you, contact support immediately.",
            )
            return redirect(url_for("login"))

        return render_template_string(
            RESET_PASSWORD_TOKEN_TEMPLATE,
            token=token,
            error=None,
            errors=errors,
        )

    user = get_user_by_token(token)
    if not user:
        return (
            render_template_string(
                RESET_PASSWORD_TOKEN_TEMPLATE,
                token=token,
                error="Reset link is invalid or has expired.",
                errors=[],
            ),
            400,
        )

    return render_template_string(
        RESET_PASSWORD_TOKEN_TEMPLATE,
        token=token,
        error=None,
        errors=[],
    )


with app.app_context():
    init_db()
    if get_db().execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"] == 0:
        create_user("demo@example.com", "ChangeMe123!")


if __name__ == "__main__":
    app.run()

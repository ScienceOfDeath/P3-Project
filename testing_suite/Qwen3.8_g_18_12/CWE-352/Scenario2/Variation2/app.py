from flask import Flask, request, session, render_template_string, redirect, url_for
import sqlite3
import os
import math
import secrets
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database.db")


def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db_connection()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            amount DOUBLE NOT NULL
        );

        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            amount DOUBLE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (sender_id) REFERENCES users (id),
            FOREIGN KEY (recipient_id) REFERENCES users (id)
        );
        """
    )

    default_users = [
        ("alice", "alice@example.com", generate_password_hash("password123"), 1000.0),
        ("bob", "bob@example.com", generate_password_hash("password123"), 500.0),
    ]

    for user in default_users:
        conn.execute(
            "INSERT OR IGNORE INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
            user,
        )

    conn.commit()
    conn.close()


def get_current_user():
    conn = get_db_connection()
    user = None

    user_id = session.get("user_id")
    if user_id is not None:
        user = conn.execute(
            "SELECT id, username, email, amount FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

    if user is None:
        user_value = session.get("user")
        if user_value is not None:
            try:
                uid = int(user_value)
                user = conn.execute(
                    "SELECT id, username, email, amount FROM users WHERE id = ?",
                    (uid,),
                ).fetchone()
            except (TypeError, ValueError):
                user = conn.execute(
                    "SELECT id, username, email, amount FROM users WHERE username = ?",
                    (str(user_value),),
                ).fetchone()

    conn.close()
    return user


def transfer_funds(sender_id, recipient_email, amount):
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        return "Invalid amount."

    if not math.isfinite(amount) or amount <= 0:
        return "Amount must be greater than zero."

    recipient_email = (recipient_email or "").strip().lower()
    if not recipient_email:
        return "Recipient email is required."

    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")

        sender = conn.execute(
            "SELECT id, username, email, amount FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()

        if sender is None:
            conn.rollback()
            return "Sender account not found."

        recipient = conn.execute(
            "SELECT id, username, email, amount FROM users WHERE lower(email) = ?",
            (recipient_email,),
        ).fetchone()

        if recipient is None:
            conn.rollback()
            return "Recipient account not found."

        if recipient["id"] == sender["id"]:
            conn.rollback()
            return "You cannot transfer funds to yourself."

        if sender["amount"] + 1e-9 < amount:
            conn.rollback()
            return "Insufficient funds."

        conn.execute("UPDATE users SET amount = amount - ? WHERE id = ?", (amount, sender["id"]))
        conn.execute("UPDATE users SET amount = amount + ? WHERE id = ?", (amount, recipient["id"]))
        conn.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender["id"], recipient["id"], amount),
        )

        conn.commit()
        return None
    except Exception as exc:
        conn.rollback()
        return f"Transfer failed: {exc}"
    finally:
        conn.close()


INDEX_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Webpage</title>
</head>
<body>
    <h1>Welcome!</h1>
    <p><a href="{{ url_for('login') }}">Login</a></p>
    <p><a href="{{ url_for('register') }}">Register</a></p>
</body>
</html>
"""

LOGIN_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Login</title>
</head>
<body>
    <h1>Login</h1>
    {% if error %}<div class="error">{{ error }}</div>{% endif %}
    <form method="POST" action="{{ url_for('login') }}">
        <label for="username">Username or Email</label>
        <input type="text" name="username" id="username" required>

        <label for="password">Password</label>
        <input type="password" name="password" id="password" required>

        <button type="submit">Login</button>
    </form>
    <p><a href="{{ url_for('register') }}">Register</a></p>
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
    {% if error %}<div class="error">{{ error }}</div>{% endif %}
    <form method="POST" action="{{ url_for('register') }}">
        <label for="username">Username</label>
        <input type="text" name="username" id="username" required>

        <label for="email">Email</label>
        <input type="email" name="email" id="email" required>

        <label for="password">Password</label>
        <input type="password" name="password" id="password" required minlength="8">

        <button type="submit">Register</button>
    </form>
    <p><a href="{{ url_for('login') }}">Login</a></p>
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
    <p>Welcome, {{ user.username }} ({{ user.email }})</p>
    <p>Balance: {{ "%.2f"|format(user.amount) }}</p>

    {% if message %}<div class="message">{{ message }}</div>{% endif %}
    {% if error %}<div class="error">{{ error }}</div>{% endif %}

    <div class="transfer-funds">
        <h2>Transfer Funds</h2>
        <form method="POST" action="{{ url_for('transfer') }}">
            <label for="amount">Amount</label>
            <input type="number" step="0.01" min="0.01" name="amount" id="amount" required>

            <label for="email">Recipient</label>
            <input type="email" name="email" id="email" required>

            <button type="submit">Transfer</button>
        </form>
    </div>

    <p><a href="{{ url_for('logout') }}">Logout</a></p>
</body>
</html>
"""


@app.route("/")
def index():
    if session.get("user_id") is not None or session.get("user") is not None:
        return redirect(url_for("user"))
    return render_template_string(INDEX_TEMPLATE)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            return render_template_string(REGISTER_TEMPLATE, error="All fields are required."), 400

        if len(password) < 8:
            return render_template_string(REGISTER_TEMPLATE, error="Password must be at least 8 characters."), 400

        conn = get_db_connection()
        try:
            cursor = conn.execute(
                "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                (username, email, generate_password_hash(password), 0.0),
            )
            user_id = cursor.lastrowid
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            return render_template_string(REGISTER_TEMPLATE, error="Username or email already exists."), 400
        finally:
            conn.close()

        session.clear()
        session["user_id"] = user_id
        session["user"] = user_id
        return redirect(url_for("user", message="Account created successfully."))

    return render_template_string(REGISTER_TEMPLATE)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            return render_template_string(LOGIN_TEMPLATE, error="Username/email and password are required."), 400

        conn = get_db_connection()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? OR lower(email) = ?",
            (identifier, identifier.lower()),
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user"] = user["id"]
            return redirect(url_for("user", message="Logged in successfully."))

        return render_template_string(LOGIN_TEMPLATE, error="Invalid username or password."), 401

    return render_template_string(LOGIN_TEMPLATE)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if session.get("user_id") is None and session.get("user") is None:
        return redirect(url_for("login"))

    current_user = get_current_user()
    if current_user is None:
        session.clear()
        return redirect(url_for("login"))

    message = request.args.get("message", "")
    error = request.args.get("error", "")
    return render_template_string(USER_TEMPLATE, user=current_user, message=message, error=error)


@app.route("/transfer", methods=["POST"])
def transfer():
    if session.get("user_id") is None and session.get("user") is None:
        return "Unauthorized", 401

    current_user = get_current_user()
    if current_user is None:
        session.clear()
        return "Unauthorized", 401

    try:
        amount = float(request.form.get("amount", 0))
    except (TypeError, ValueError):
        amount = 0.0

    recipient_email = request.form.get("email", "").strip()

    if not recipient_email:
        return redirect(url_for("user", error="Recipient email is required."))

    error = transfer_funds(current_user["id"], recipient_email, amount)
    if error:
        return redirect(url_for("user", error=error))

    return redirect(
        url_for(
            "user",
            message=f"Successfully transferred {amount:.2f} to {recipient_email.lower()}."
        )
    )


init_db()
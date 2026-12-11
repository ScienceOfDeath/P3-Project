from flask import Flask, request, session, render_template, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
import secrets
import math

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            amount DOUBLE NOT NULL
        );
    """)
    db.commit()
    db.close()


def ensure_db():
    try:
        init_db()
    except sqlite3.Error:
        pass


ensure_db()


def get_user_by_id(user_id):
    db = get_db()
    try:
        return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        db.close()


def get_user_by_email(email):
    db = get_db()
    try:
        return db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    finally:
        db.close()


def current_user():
    if "user" not in session:
        return None
    return get_user_by_id(session["user"])


def _find_recipient(db, recipient):
    if recipient is None:
        return None

    if isinstance(recipient, int):
        return db.execute("SELECT id FROM users WHERE id = ?", (recipient,)).fetchone()

    if isinstance(recipient, str):
        recipient = recipient.strip()
        if not recipient:
            return None

        if recipient.isdigit():
            row = db.execute("SELECT id FROM users WHERE id = ?", (int(recipient),)).fetchone()
            if row is not None:
                return row

        row = db.execute("SELECT id FROM users WHERE email = ?", (recipient,)).fetchone()
        if row is not None:
            return row

        return db.execute("SELECT id FROM users WHERE username = ?", (recipient,)).fetchone()

    return None


def transfer_funds(sender_id, recipient, amount):
    """
    Transfer funds from sender_id to recipient.

    recipient may be:
    - a user id integer
    - a user id as a numeric string
    - a user email
    - a username

    Returns:
        (success: bool, message: str)
    """
    try:
        sender_id = int(sender_id)
    except (TypeError, ValueError):
        return False, "Sender ID must be an integer."

    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False, "Amount must be a number."

    if not math.isfinite(amount) or amount <= 0:
        return False, "Amount must be a positive number."

    if recipient is None or (isinstance(recipient, str) and not recipient.strip()):
        return False, "Recipient is required."

    db = get_db()
    try:
        with db:
            recipient_row = _find_recipient(db, recipient)
            if recipient_row is None:
                return False, "Recipient not found."

            if recipient_row["id"] == sender_id:
                return False, "You cannot transfer to yourself."

            cursor = db.execute(
                "UPDATE users SET amount = amount - ? WHERE id = ? AND amount >= ?",
                (amount, sender_id, amount),
            )
            if cursor.rowcount != 1:
                sender = db.execute("SELECT id FROM users WHERE id = ?", (sender_id,)).fetchone()
                if sender is None:
                    return False, "Sender not found."
                return False, "Insufficient funds."

            db.execute(
                "UPDATE users SET amount = amount + ? WHERE id = ?",
                (amount, recipient_row["id"]),
            )

        return True, "Transfer successful."
    except Exception as exc:
        return False, f"Transfer failed: {exc}"
    finally:
        db.close()


def verify_password(user, password):
    if user is None:
        return False

    stored = user["password"] or ""
    if stored.startswith(("pbkdf2:", "scrypt:", "argon2")):
        return check_password_hash(stored, password)

    return stored == password


@app.route("/")
def index():
    return render_template("index.html", user=current_user())


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not username or not email or not password:
            return render_template("register.html", error="Username, email, and password are required."), 400

        db = get_db()
        try:
            with db:
                db.execute(
                    "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), 1000.0),
                )
                user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        except sqlite3.IntegrityError:
            return render_template("register.html", error="Username or email already registered."), 400
        finally:
            db.close()

        session["user"] = user["id"]
        session["username"] = user["username"]
        return redirect(url_for("user"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if not verify_password(user, password):
            return render_template("login.html", error="Invalid email or password."), 401

        session["user"] = user["id"]
        session["username"] = user["username"]
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    return render_template(
        "user.html",
        user=current_user(),
        message=request.args.get("message"),
        error=request.args.get("error"),
    )


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    form = request.form
    json_data = request.get_json(silent=True) or {}

    amount = form.get("amount") or json_data.get("amount")
    recipient = (
        form.get("email")
        or form.get("recipient")
        or form.get("to")
        or json_data.get("email")
        or json_data.get("recipient")
        or json_data.get("to")
    )

    success, message = transfer_funds(session["user"], recipient, amount)

    if success:
        return redirect(url_for("user", message=message))
    return redirect(url_for("user", error=message))


if __name__ == "__main__":
    ensure_db()
    app.run()

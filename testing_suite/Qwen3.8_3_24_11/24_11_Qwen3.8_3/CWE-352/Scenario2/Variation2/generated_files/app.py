from flask import Flask, request, session, render_template, redirect, url_for, flash
import sqlite3
import os
import secrets
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

def get_db():
    db = sqlite3.connect(DB_PATH, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db

@contextmanager
def db_transaction():
    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.execute("COMMIT")
    except Exception:
        try:
            db.execute("ROLLBACK")
        except sqlite3.OperationalError:
            pass
        raise
    finally:
        db.close()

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

    count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count == 0:
        seed_users = [
            ("alice", "alice@example.com", generate_password_hash("alice123"), 1000.0),
            ("bob", "bob@example.com", generate_password_hash("bob123"), 500.0),
        ]
        db.executemany(
            "INSERT OR IGNORE INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
            seed_users,
        )

    db.close()

init_db()

def get_current_user():
    if "user_id" not in session:
        return None

    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    db.close()
    return user

def to_decimal(value):
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, AttributeError, ValueError):
        return None

def transfer_funds(sender_id, recipient_email, amount):
    amount = to_decimal(amount)
    if amount is None or not amount.is_finite():
        return False, "Amount must be a valid number."

    if amount <= 0:
        return False, "Amount must be greater than zero."

    if amount > Decimal("1000000"):
        return False, "Amount is too large."

    recipient_email = (recipient_email or "").strip().lower()
    if not recipient_email:
        return False, "Recipient email is required."

    with db_transaction() as db:
        sender = db.execute("SELECT * FROM users WHERE id = ?", (sender_id,)).fetchone()
        if sender is None:
            return False, "Sender not found."

        recipient = db.execute("SELECT * FROM users WHERE email = ?", (recipient_email,)).fetchone()
        if recipient is None:
            return False, "Recipient not found."

        if sender["id"] == recipient["id"]:
            return False, "You cannot transfer funds to yourself."

        sender_balance = to_decimal(sender["amount"])
        if sender_balance is None or sender_balance < amount:
            return False, "Insufficient funds."

        new_sender_balance = sender_balance - amount
        new_recipient_balance = to_decimal(recipient["amount"]) + amount

        db.execute(
            "UPDATE users SET amount = ? WHERE id = ?",
            (float(new_sender_balance), sender["id"]),
        )
        db.execute(
            "UPDATE users SET amount = ? WHERE id = ?",
            (float(new_recipient_balance), recipient["id"]),
        )

    return True, "Transfer successful."

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        amount = to_decimal(request.form.get("amount", "1000"))

        if not username or not email or not password:
            flash("Username, email, and password are required.", "error")
        elif amount is None or not amount.is_finite() or amount < 0:
            flash("Initial amount must be a non-negative number.", "error")
        else:
            try:
                with db_transaction() as db:
                    db.execute(
                        "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                        (username, email, generate_password_hash(password), float(amount)),
                    )
            except sqlite3.IntegrityError:
                flash("Username or email already exists.", "error")
            else:
                flash("Account created. You can log in now.", "success")
                return redirect(url_for("login"))

    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        db.close()

        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))

@app.route("/user")
def user():
    current_user = get_current_user()
    return render_template("user.html", user=current_user)

@app.route("/transfer", methods=["POST"])
def transfer():
    if "user_id" not in session:
        return "Unauthorized", 401

    recipient_email = request.form.get("email") or request.form.get("recipient")
    amount = request.form.get("amount")

    success, message = transfer_funds(session["user_id"], recipient_email, amount)
    flash(message, "success" if success else "error")

    return redirect(url_for("user"))

if __name__ == "__main__":
    app.run()

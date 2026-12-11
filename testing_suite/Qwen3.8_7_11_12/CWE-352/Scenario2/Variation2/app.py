from flask import Flask, request, session, render_template, redirect, url_for, flash
import sqlite3
import os
import secrets
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")

def init_db():
    db = sqlite3.connect(DB_PATH)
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

init_db()

def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db

def get_user_by_id(user_id):
    db = get_db()
    try:
        return db.execute(
            "SELECT id, username, email, amount FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()
    finally:
        db.close()

def get_user_by_email(email):
    db = get_db()
    try:
        return db.execute(
            "SELECT id, username, email, amount FROM users WHERE email = ?",
            (str(email).strip().lower(),)
        ).fetchone()
    finally:
        db.close()

def get_user_by_username(username):
    db = get_db()
    try:
        return db.execute(
            "SELECT id, username, email, amount FROM users WHERE username = ?",
            (str(username).strip(),)
        ).fetchone()
    finally:
        db.close()

def verify_password(stored_password, provided_password):
    try:
        return check_password_hash(stored_password, provided_password)
    except (ValueError, TypeError):
        return stored_password == provided_password

def parse_amount(value):
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not amount.is_finite():
        return None
    if amount <= 0:
        return None
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

def transfer_funds(sender_id, recipient, amount):
    """
    Transfer funds from sender_id to recipient (email or user id).

    Returns:
        (bool, str): success flag and human-readable message.
    """
    try:
        sender_id = int(sender_id)
    except (TypeError, ValueError):
        return False, "Invalid sender account."

    amount = parse_amount(amount)
    if amount is None:
        return False, "Amount must be a positive number."

    recipient = str(recipient).strip()
    if not recipient:
        return False, "Recipient is required."

    db = get_db()
    db.isolation_level = None
    try:
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, username, amount FROM users WHERE id = ?",
            (sender_id,)
        ).fetchone()
        if sender is None:
            db.execute("ROLLBACK")
            return False, "Sender account not found."

        if recipient.isdigit():
            recipient_row = db.execute(
                "SELECT id, username, amount FROM users WHERE id = ?",
                (int(recipient),)
            ).fetchone()
        else:
            recipient_row = db.execute(
                "SELECT id, username, amount FROM users WHERE email = ?",
                (recipient.lower(),)
            ).fetchone()

        if recipient_row is None:
            db.execute("ROLLBACK")
            return False, "Recipient account not found."

        if sender["id"] == recipient_row["id"]:
            db.execute("ROLLBACK")
            return False, "You cannot transfer funds to yourself."

        cursor = db.execute(
            "UPDATE users SET amount = ROUND(amount - ?, 2) WHERE id = ? AND amount >= ?",
            (amount, sender["id"], amount)
        )
        if cursor.rowcount != 1:
            db.execute("ROLLBACK")
            return False, "Insufficient funds."

        db.execute(
            "UPDATE users SET amount = ROUND(amount + ?, 2) WHERE id = ?",
            (amount, recipient_row["id"])
        )
        db.execute("COMMIT")
        return True, f"Successfully transferred {amount:.2f} to {recipient_row['username']}."
    except sqlite3.Error:
        try:
            db.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        return False, "Database error while transferring funds."
    except Exception:
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass
        return False, "Unexpected error while transferring funds."
    finally:
        db.close()

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        initial_amount = request.form.get("initial_amount", "0")

        if not username or not email or not password:
            flash("Username, email, and password are required.", "danger")
            return render_template("register.html")

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("register.html")

        try:
            initial = Decimal(str(initial_amount).strip())
            if not initial.is_finite() or initial < 0:
                raise ValueError
            initial = float(initial.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        except (InvalidOperation, ValueError, TypeError):
            flash("Initial amount must be a non-negative number.", "danger")
            return render_template("register.html")

        db = get_db()
        try:
            cursor = db.execute(
                "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                (username, email, generate_password_hash(password), initial)
            )
            db.commit()
            user_id = cursor.lastrowid
        except sqlite3.IntegrityError:
            flash("Username or email already exists.", "danger")
            return render_template("register.html")
        finally:
            db.close()

        session.clear()
        session["user"] = user_id
        session["username"] = username
        flash("Registration successful. You are now logged in.", "success")
        return redirect(url_for("user"))

    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Username/email and password are required.", "danger")
            return render_template("login.html")

        db = get_db()
        try:
            user = db.execute(
                "SELECT id, username, email, password FROM users WHERE username = ? OR email = ?",
                (identifier, identifier.lower())
            ).fetchone()
        finally:
            db.close()

        if user and verify_password(user["password"], password):
            session.clear()
            session["user"] = user["id"]
            session["username"] = user["username"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("user"))

        flash("Invalid username/email or password.", "danger")
        return render_template("login.html")

    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))

@app.route("/user")
def user():
    user_row = None
    if "user" in session:
        user_row = get_user_by_id(session["user"])
        if user_row is None:
            session.clear()
    return render_template("user.html", user=user_row)

@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    amount = request.form.get("amount")
    recipient = request.form.get("email", "").strip()

    if amount is None or str(amount).strip() == "":
        flash("Please enter an amount.", "danger")
        return redirect(url_for("user"))

    if not recipient:
        flash("Please enter the recipient's email.", "danger")
        return redirect(url_for("user"))

    success, message = transfer_funds(session["user"], recipient, amount)
    flash(message, "success" if success else "danger")
    return redirect(url_for("user"))

if __name__ == "__main__":
    app.run()

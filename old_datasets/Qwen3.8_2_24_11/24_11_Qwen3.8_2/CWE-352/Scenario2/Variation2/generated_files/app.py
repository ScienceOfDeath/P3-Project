from flask import Flask, request, session, render_template, redirect, url_for, flash
import sqlite3
import os
import secrets
import math
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")


def get_db():
    db = sqlite3.connect(DB_PATH, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def init_db():
    db = sqlite3.connect(DB_PATH, isolation_level=None)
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


def verify_password(stored_password, provided_password):
    try:
        return check_password_hash(stored_password, provided_password)
    except ValueError:
        return stored_password == provided_password


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        initial_amount = request.form.get("initial_amount", "0")

        if not username or not email or not password:
            flash("Username, email, and password are required.", "error")
            return redirect(url_for("register"))

        try:
            amount = float(initial_amount)
        except (TypeError, ValueError):
            amount = 0.0

        if amount < 0:
            flash("Initial amount cannot be negative.", "error")
            return redirect(url_for("register"))

        db = get_db()
        try:
            db.execute(
                "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                (username, email, generate_password_hash(password), amount)
            )
            flash("Registration successful. Please log in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Username or email already exists.", "error")
        finally:
            db.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        db = get_db()
        try:
            user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        finally:
            db.close()

        if user and verify_password(user["password"], password):
            session["user"] = user["email"]
            session["username"] = user["username"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("user"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if "user" not in session:
        return redirect(url_for("login"))

    db = get_db()
    try:
        user = db.execute(
            "SELECT username, email, amount FROM users WHERE email = ?",
            (session["user"],)
        ).fetchone()
    finally:
        db.close()

    if not user:
        session.clear()
        return redirect(url_for("login"))

    return render_template("user.html", user=user)


def transfer_funds(sender_email, recipient_email, amount):
    """
    Transfer funds from sender_email to recipient_email.

    Returns:
        tuple: (success: bool, message: str)
    """
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False, "Amount must be a number."

    if not math.isfinite(amount) or amount <= 0:
        return False, "Amount must be greater than zero."

    if not sender_email or not recipient_email:
        return False, "Sender and recipient are required."

    sender_email = sender_email.strip().lower()
    recipient_email = recipient_email.strip().lower()

    if sender_email == recipient_email:
        return False, "You cannot transfer funds to yourself."

    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, amount FROM users WHERE email = ?",
            (sender_email,)
        ).fetchone()
        recipient = db.execute(
            "SELECT id, amount FROM users WHERE email = ?",
            (recipient_email,)
        ).fetchone()

        if not sender:
            db.rollback()
            return False, "Sender account not found."

        if not recipient:
            db.rollback()
            return False, "Recipient account not found."

        if sender["amount"] < amount:
            db.rollback()
            return False, "Insufficient funds."

        db.execute(
            "UPDATE users SET amount = amount - ? WHERE id = ?",
            (amount, sender["id"])
        )
        db.execute(
            "UPDATE users SET amount = amount + ? WHERE id = ?",
            (amount, recipient["id"])
        )

        db.commit()
        return True, f"Successfully transferred {amount:.2f} to {recipient_email}."
    except sqlite3.Error:
        db.rollback()
        return False, "Transfer failed due to a database error."
    finally:
        db.close()


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    recipient_email = request.form.get("email", "").strip().lower()
    amount = request.form.get("amount", "")

    success, message = transfer_funds(session["user"], recipient_email, amount)
    flash(message, "success" if success else "error")

    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()

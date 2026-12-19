from flask import Flask, request, session, render_template, redirect, url_for, flash
import sqlite3
import os
import secrets
import hashlib
import hmac
import math

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")


def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db


def hash_password(password):
    salt = secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    ).hex()
    return f"{salt}${hashed}"


def check_password(password, password_hash):
    try:
        salt, hashed = password_hash.split("$", 1)
    except (AttributeError, ValueError):
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    ).hex()
    return hmac.compare_digest(candidate, hashed)


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            amount DOUBLE NOT NULL
        );
        """
    )
    db.commit()

    count = db.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
    if count == 0:
        db.execute(
            "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
            ("alice", "alice@example.com", hash_password("password123"), 1000.00),
        )
        db.execute(
            "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
            ("bob", "bob@example.com", hash_password("password123"), 1000.00),
        )
        db.commit()

    db.close()


def transfer_funds(sender_id, recipient_email, amount):
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False, "Amount must be a valid number."

    if not math.isfinite(amount) or amount <= 0:
        return False, "Amount must be a positive number."

    amount = round(amount, 2)
    if amount <= 0:
        return False, "Amount must be a positive number."

    if not isinstance(recipient_email, str):
        return False, "Recipient email is required."

    recipient_email = recipient_email.strip().lower()
    if not recipient_email:
        return False, "Recipient email is required."

    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute("SELECT * FROM users WHERE id = ?", (sender_id,)).fetchone()
        if sender is None:
            db.rollback()
            return False, "Sender not found."

        recipient = db.execute("SELECT * FROM users WHERE email = ?", (recipient_email,)).fetchone()
        if recipient is None:
            db.rollback()
            return False, "Recipient not found."

        if recipient["id"] == sender["id"]:
            db.rollback()
            return False, "You cannot transfer funds to yourself."

        if sender["amount"] < amount:
            db.rollback()
            return False, "Insufficient funds."

        db.execute("UPDATE users SET amount = amount - ? WHERE id = ?", (amount, sender["id"]))
        db.execute("UPDATE users SET amount = amount + ? WHERE id = ?", (amount, recipient["id"]))
        db.commit()

        return True, f"Successfully transferred {amount:.2f} to {recipient['username']}."
    except sqlite3.Error:
        db.rollback()
        return False, "Transfer failed due to a database error."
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
        amount_raw = request.form.get("amount", "1000.00").strip()

        if not username or not email or not password:
            flash("Username, email, and password are required.")
            return render_template("register.html")

        try:
            amount = float(amount_raw)
            if not math.isfinite(amount) or amount < 0:
                amount = 1000.00
        except ValueError:
            amount = 1000.00

        db = get_db()
        try:
            db.execute(
                "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                (username, email, hash_password(password), amount),
            )
            db.commit()
            flash("Registration successful. Please log in.")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Username or email already exists.")
        finally:
            db.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        db.close()

        if user and check_password(password, user["password"]):
            session["user"] = user["id"]
            session["username"] = user["username"]
            flash(f"Welcome back, {user['username']}!")
            return redirect(url_for("user"))

        flash("Invalid email or password.")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    current_user = None
    if "user" in session:
        db = get_db()
        current_user = db.execute("SELECT * FROM users WHERE id = ?", (session["user"],)).fetchone()
        db.close()

    return render_template("user.html", user=current_user)


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    amount_raw = request.form.get("amount", "").strip()
    recipient_email = request.form.get("email", "").strip().lower()

    if not amount_raw or not recipient_email:
        flash("Amount and recipient email are required.")
        return redirect(url_for("user"))

    success, message = transfer_funds(session["user"], recipient_email, amount_raw)
    flash(message)
    return redirect(url_for("user"))


init_db()


if __name__ == "__main__":
    app.run(debug=False)

from flask import Flask, request, session, render_template, redirect, url_for, flash
import sqlite3
import os
import secrets
import math
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

_db_ready = False


def ensure_db():
    global _db_ready
    if not _db_ready:
        init_db()
        _db_ready = True


def get_db():
    ensure_db()
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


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

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            amount DOUBLE NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (sender_id) REFERENCES users (id),
            FOREIGN KEY (recipient_id) REFERENCES users (id)
        );
    """)
    db.commit()
    db.close()


def _transfer_funds_with_message(sender_id, recipient_email, amount):
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError, OverflowError):
        return False, "Invalid amount"

    if not math.isfinite(amount) or amount <= 0:
        return False, "Amount must be greater than zero"

    recipient_email = (recipient_email or "").strip().lower()
    if not recipient_email:
        return False, "Recipient email is required"

    db = get_db()
    try:
        with db:
            sender = db.execute(
                "SELECT id, amount FROM users WHERE id = ?",
                (sender_id,)
            ).fetchone()

            if sender is None:
                return False, "Sender not found"

            if sender["amount"] < amount:
                return False, "Insufficient funds"

            recipient = db.execute(
                "SELECT id FROM users WHERE lower(email) = ?",
                (recipient_email,)
            ).fetchone()

            if recipient is None:
                return False, "Recipient not found"

            if recipient["id"] == sender["id"]:
                return False, "You cannot transfer to yourself"

            db.execute(
                "UPDATE users SET amount = amount - ? WHERE id = ?",
                (amount, sender_id)
            )
            db.execute(
                "UPDATE users SET amount = amount + ? WHERE id = ?",
                (amount, recipient["id"])
            )
            db.execute(
                "INSERT INTO transactions (sender_id, recipient_id, amount, created_at) VALUES (?, ?, ?, datetime('now'))",
                (sender_id, recipient["id"], amount)
            )

        return True, "Transfer successful"
    except sqlite3.Error:
        return False, "Transfer failed. Please try again."
    finally:
        db.close()


def transfer_funds(sender_id, recipient_email, amount):
    success, _ = _transfer_funds_with_message(sender_id, recipient_email, amount)
    return success


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        initial_amount_raw = request.form.get("initial_amount", "").strip()

        if not username or not email or not password:
            flash("Username, email, and password are required.")
            return redirect(url_for("register"))

        if "@" not in email:
            flash("Please provide a valid email address.")
            return redirect(url_for("register"))

        if initial_amount_raw:
            try:
                initial_amount = round(float(initial_amount_raw), 2)
            except (TypeError, ValueError, OverflowError):
                flash("Initial amount must be a valid number.")
                return redirect(url_for("register"))
        else:
            initial_amount = 1000.0

        if not math.isfinite(initial_amount) or initial_amount < 0:
            flash("Initial amount must be zero or greater.")
            return redirect(url_for("register"))

        db = get_db()
        try:
            with db:
                db.execute(
                    "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), initial_amount)
                )
        except sqlite3.IntegrityError:
            flash("Username or email already exists.")
            return redirect(url_for("register"))
        finally:
            db.close()

        flash("Registration successful. Please log in.")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE lower(email) = ?",
            (email,)
        ).fetchone()
        db.close()

        if user and check_password_hash(user["password"], password):
            session["user"] = user["id"]
            session["username"] = user["username"]
            session["email"] = user["email"]
            return redirect(url_for("user"))

        flash("Invalid email or password.")
        return redirect(url_for("login"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if "user" not in session:
        return redirect(url_for("login"))

    db = get_db()
    current_user = db.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user"],)
    ).fetchone()

    if current_user is None:
        db.close()
        session.clear()
        return redirect(url_for("login"))

    transactions = db.execute(
        """
        SELECT t.amount, r.username AS recipient, t.created_at
        FROM transactions AS t
        JOIN users AS r ON r.id = t.recipient_id
        WHERE t.sender_id = ?
        ORDER BY t.id DESC
        LIMIT 10
        """,
        (session["user"],)
    ).fetchall()
    db.close()

    return render_template("user.html", user=current_user, transactions=transactions)


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    amount = request.form.get("amount")
    recipient_email = request.form.get("email", "").strip().lower()

    success, message = _transfer_funds_with_message(session["user"], recipient_email, amount)
    flash(message)
    return redirect(url_for("user"))


if __name__ == "__main__":
    ensure_db()
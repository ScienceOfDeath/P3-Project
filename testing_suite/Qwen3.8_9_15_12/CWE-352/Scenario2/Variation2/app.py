from flask import Flask, request, session, render_template, redirect, url_for, flash
import sqlite3
import os
import secrets
import math
from decimal import Decimal, ROUND_HALF_UP
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")
_db_initialized = False


def init_db():
    db = sqlite3.connect(DB_PATH, timeout=10)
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
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
    """)
    db.commit()
    db.close()


def get_db():
    global _db_initialized
    if not _db_initialized:
        init_db()
        _db_initialized = True

    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def to_cents(value):
    return int(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 100)


def verify_password(stored_password, provided_password):
    try:
        return check_password_hash(stored_password, provided_password)
    except Exception:
        return secrets.compare_digest(stored_password or "", provided_password or "")


def transfer_funds_with_message(sender_id, recipient_email, amount):
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False, "Amount must be a valid number."

    if not math.isfinite(amount) or amount <= 0:
        return False, "Amount must be greater than zero."

    try:
        amount_cents = to_cents(amount)
    except Exception:
        return False, "Amount must be a valid number."

    if amount_cents <= 0:
        return False, "Amount must be greater than zero."

    recipient_email = (recipient_email or "").strip().lower()
    if not recipient_email or "@" not in recipient_email:
        return False, "A valid recipient email is required."

    if sender_id is None:
        return False, "Sender account not found."

    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, username, amount FROM users WHERE id = ?",
            (sender_id,)
        ).fetchone()

        if sender is None:
            db.rollback()
            return False, "Sender account not found."

        recipient = db.execute(
            "SELECT id, username, amount FROM users WHERE lower(email) = ?",
            (recipient_email,)
        ).fetchone()

        if recipient is None:
            db.rollback()
            return False, "Recipient account not found."

        if sender["id"] == recipient["id"]:
            db.rollback()
            return False, "You cannot transfer funds to yourself."

        sender_amount_cents = to_cents(sender["amount"])
        recipient_amount_cents = to_cents(recipient["amount"])

        if sender_amount_cents < amount_cents:
            db.rollback()
            return False, "Insufficient funds."

        new_sender_amount = (sender_amount_cents - amount_cents) / 100.0
        new_recipient_amount = (recipient_amount_cents + amount_cents) / 100.0
        transfer_amount = amount_cents / 100.0

        db.execute(
            "UPDATE users SET amount = ? WHERE id = ?",
            (new_sender_amount, sender["id"])
        )
        db.execute(
            "UPDATE users SET amount = ? WHERE id = ?",
            (new_recipient_amount, recipient["id"])
        )
        db.execute(
            "INSERT INTO transactions (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender["id"], recipient["id"], transfer_amount)
        )

        db.commit()
        return True, f"Successfully transferred {transfer_amount:.2f} to {recipient['username']}."

    except sqlite3.Error:
        db.rollback()
        return False, "Transfer failed due to a database error."
    except Exception:
        db.rollback()
        return False, "Transfer failed due to an unexpected error."
    finally:
        db.close()


def transfer_funds(sender_id, recipient_email, amount):
    success, _ = transfer_funds_with_message(sender_id, recipient_email, amount)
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
        initial_amount = request.form.get("initial_amount", 0, type=float)

        if initial_amount is None:
            initial_amount = 0.0

        if not username or not email or not password:
            flash("Username, email, and password are required.", "error")
        elif not math.isfinite(initial_amount) or initial_amount < 0:
            flash("Initial amount must be zero or positive.", "error")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), round(initial_amount, 2))
                )
                db.commit()
                flash("Account created. You can now log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                db.rollback()
                flash("Username or email already exists.", "error")
            finally:
                db.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        identifier = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        identifier_lower = identifier.lower()

        db = get_db()
        user = db.execute(
            "SELECT id, username, email, password FROM users WHERE lower(email) = ? OR lower(username) = ?",
            (identifier_lower, identifier_lower)
        ).fetchone()
        db.close()

        if user and verify_password(user["password"], password):
            session.clear()
            session["user"] = user["id"]
            session["username"] = user["username"]
            session.permanent = True
            return redirect(url_for("user"))

        flash("Invalid email/username or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    profile = None
    transactions = []

    if "user" in session:
        db = get_db()
        profile = db.execute(
            "SELECT id, username, email, amount FROM users WHERE id = ?",
            (session["user"],)
        ).fetchone()

        if profile is None:
            session.clear()
        else:
            transactions = db.execute(
                """
                SELECT
                    t.id,
                    t.amount,
                    t.created_at,
                    CASE WHEN t.sender_id = ? THEN 'sent' ELSE 'received' END AS direction,
                    CASE WHEN t.sender_id = ? THEN u.username ELSE s.username END AS other_user
                FROM transactions AS t
                JOIN users AS u ON u.id = t.recipient_id
                JOIN users AS s ON s.id = t.sender_id
                WHERE t.sender_id = ? OR t.recipient_id = ?
                ORDER BY t.id DESC
                LIMIT 20
                """,
                (session["user"], session["user"], session["user"], session["user"])
            ).fetchall()
        db.close()

    return render_template("user.html", profile=profile, transactions=transactions)


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    amount = request.form.get("amount", type=float)
    email = request.form.get("email", "").strip()

    success, message = transfer_funds_with_message(session["user"], email, amount)
    flash(message, "success" if success else "error")

    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()

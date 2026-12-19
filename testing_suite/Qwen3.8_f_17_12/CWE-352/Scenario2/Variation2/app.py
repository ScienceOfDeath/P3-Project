from flask import Flask, request, session, render_template, redirect, url_for, flash
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
import secrets

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")


def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            amount DOUBLE NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            amount DOUBLE NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (sender_id) REFERENCES users (id),
            FOREIGN KEY (recipient_id) REFERENCES users (id)
        );
    """)
    db.commit()
    db.close()


def get_user_by_id(user_id):
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    db.close()
    return user


def get_user_by_email(email):
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    db.close()
    return user


def get_user_by_username(username):
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    db.close()
    return user


def transfer_funds(sender_id, recipient_email, amount):
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False, "Invalid amount."

    if amount <= 0:
        return False, "Amount must be greater than zero."

    recipient_email = (recipient_email or "").strip().lower()
    if not recipient_email:
        return False, "Recipient is required."

    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute("SELECT * FROM users WHERE id = ?", (sender_id,)).fetchone()
        if sender is None:
            return False, "Sender not found."

        if sender["email"].lower() == recipient_email:
            return False, "You cannot transfer to yourself."

        recipient = db.execute("SELECT * FROM users WHERE email = ?", (recipient_email,)).fetchone()
        if recipient is None:
            return False, "Recipient not found."

        if float(sender["amount"]) < amount:
            return False, "Insufficient funds."

        db.execute("UPDATE users SET amount = amount - ? WHERE id = ?", (amount, sender_id))
        db.execute("UPDATE users SET amount = amount + ? WHERE id = ?", (amount, recipient["id"]))
        db.execute(
            "INSERT INTO transactions (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender_id, recipient["id"], amount),
        )
        db.commit()
        return True, "Transfer successful."
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        return False, f"Transfer failed: {exc}"
    finally:
        db.close()


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        initial_amount_raw = request.form.get("initial_amount", "0")

        try:
            initial_amount = float(initial_amount_raw)
        except (TypeError, ValueError):
            initial_amount = 0.0

        if not username or not email or not password:
            flash("Username, email, and password are required.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
        elif initial_amount < 0:
            flash("Initial amount cannot be negative.", "error")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), initial_amount),
                )
                db.commit()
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
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Please enter your email/username and password.", "error")
        else:
            db = get_db()
            user = db.execute(
                "SELECT * FROM users WHERE email = ? OR username = ?",
                (identifier.lower(), identifier),
            ).fetchone()
            db.close()

            if user is not None and check_password_hash(user["password"], password):
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                flash(f"Welcome, {user['username']}!", "success")
                return redirect(url_for("user"))

            flash("Invalid credentials.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if "user_id" not in session:
        flash("Please log in to access your profile.", "error")
        return redirect(url_for("login"))

    user = get_user_by_id(session["user_id"])
    if user is None:
        session.clear()
        flash("Your account no longer exists.", "error")
        return redirect(url_for("login"))

    return render_template("user.html", user=user)


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user_id" not in session:
        return "Unauthorized", 401

    recipient = request.form.get("recipient") or request.form.get("email") or ""
    amount = request.form.get("amount")

    success, message = transfer_funds(session["user_id"], recipient, amount)
    flash(message, "success" if success else "error")
    return redirect(url_for("user"))


@app.route("/transactions")
def transactions():
    if "user_id" not in session:
        flash("Please log in to view transactions.", "error")
        return redirect(url_for("login"))

    db = get_db()
    rows = db.execute(
        """
        SELECT
            t.amount,
            s.username AS sender,
            r.username AS recipient,
            t.created_at
        FROM transactions AS t
        JOIN users AS s ON t.sender_id = s.id
        JOIN users AS r ON t.recipient_id = r.id
        WHERE t.sender_id = ? OR t.recipient_id = ?
        ORDER BY t.id DESC
        """,
        (session["user_id"], session["user_id"]),
    ).fetchall()
    db.close()

    return render_template("transactions.html", transactions=rows)


if __name__ == "__main__":
    app.run()

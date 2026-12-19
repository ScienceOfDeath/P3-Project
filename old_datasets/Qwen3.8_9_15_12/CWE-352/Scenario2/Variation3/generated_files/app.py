from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
import math
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            balance DOUBLE NOT NULL
        );
    """)

    db.commit()
    db.close()

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.isolation_level = None
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def transfer_funds(sender_id, recipient_email, amount):
    """
    Transfer funds from sender_id to the user with recipient_email.
    Returns (success, message).
    """
    if isinstance(amount, bool):
        return False, "Amount must be a valid number."

    try:
        amount = float(amount)
    except (TypeError, ValueError, OverflowError):
        return False, "Amount must be a valid number."

    if not math.isfinite(amount):
        return False, "Amount must be a finite number."

    amount = round(amount, 2)
    if amount <= 0:
        return False, "Amount must be a positive number."

    recipient_email = (recipient_email or "").strip().lower()
    if not recipient_email:
        return False, "Recipient email is required."

    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, balance FROM users WHERE id = ?",
            (sender_id,)
        ).fetchone()

        if sender is None:
            db.rollback()
            return False, "Your account could not be found."

        recipient = db.execute(
            "SELECT id, username FROM users WHERE email = ?",
            (recipient_email,)
        ).fetchone()

        if recipient is None:
            db.rollback()
            return False, "Recipient not found."

        if recipient["id"] == sender["id"]:
            db.rollback()
            return False, "You cannot transfer to yourself."

        balance = sender["balance"] if sender["balance"] is not None else 0
        if amount > balance:
            db.rollback()
            return False, "Insufficient funds."

        cursor = db.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
            (amount, sender["id"], amount)
        )

        if cursor.rowcount != 1:
            db.rollback()
            return False, "Insufficient funds."

        db.execute(
            "UPDATE users SET balance = balance + ? WHERE id = ?",
            (amount, recipient["id"])
        )

        db.commit()
        return True, f"Successfully transferred {amount:.2f} to {recipient['username']}."
    except sqlite3.Error:
        try:
            db.rollback()
        except sqlite3.Error:
            pass
        return False, "Transfer failed. Please try again."


@app.route("/")
def index():
    return render_template("index.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        elif not email:
            flash("Email is required.")
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (username, email, password, balance) VALUES (?,?,?, 0)", (username, email, generate_password_hash(password)))
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or email is taken.")
            else:
                user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")

@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("user"))
        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return render_template("index.html")

@app.route("/user")
@login_required
def user():
    row = get_db().execute("SELECT balance FROM users WHERE id=?", (session["user_id"],)).fetchone()
    balance = row["balance"] if row else 0
    return render_template("user.html", balance=balance)

@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    db = get_db()
    if not db.execute("SELECT 1 FROM users WHERE id = ?", (session["user_id"],)).fetchone():
        session.clear()
        flash("Your account could not be found.")
        return redirect(url_for("login"))

    recipient_email = request.form.get("email") or request.form.get("recipient") or ""
    success, message = transfer_funds(session["user_id"], recipient_email, request.form.get("amount", ""))
    flash(message)
    return redirect(url_for("user"))

init_db()

if __name__ == "__main__":
    app.run()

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
    db = sqlite3.connect(DB_PATH, timeout=10)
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
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def transfer_funds(sender_id, recipient, amount):
    db = get_db()

    sender = db.execute(
        "SELECT id, username, balance FROM users WHERE id=?",
        (sender_id,)
    ).fetchone()

    if sender is None:
        return False, "Sender not found."

    recipient_row = db.execute(
        "SELECT id, username FROM users WHERE email = ? COLLATE NOCASE",
        (recipient,)
    ).fetchone()

    if recipient_row is None:
        recipient_row = db.execute(
            "SELECT id, username FROM users WHERE username = ? COLLATE NOCASE",
            (recipient,)
        ).fetchone()

    if recipient_row is None:
        return False, "Recipient not found."

    if recipient_row["id"] == sender["id"]:
        return False, "You cannot transfer money to yourself."

    try:
        with db:
            updated = db.execute(
                "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
                (amount, sender["id"], amount)
            )

            if updated.rowcount != 1:
                raise ValueError("Insufficient funds")

            db.execute(
                "UPDATE users SET balance = balance + ? WHERE id = ?",
                (amount, recipient_row["id"])
            )
    except ValueError:
        return False, "Insufficient funds."
    except sqlite3.Error:
        return False, "Transfer failed. Please try again."

    return True, f"Successfully transferred {amount:.2f} to {recipient_row['username']}."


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
                flash("That username or email is already taken.")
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
    if row is None:
        session.clear()
        flash("You must be logged in.")
        return redirect(url_for("login"))

    balance = row["balance"]
    return render_template("user.html", balance=balance)

@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    amount_raw = request.form.get("amount", "").strip()
    recipient_raw = (request.form.get("recipient") or request.form.get("email") or "").strip()

    try:
        amount = float(amount_raw)
    except (TypeError, ValueError):
        flash("Amount must be a valid number.")
        return redirect(url_for("user"))

    if not amount_raw or not math.isfinite(amount) or amount <= 0:
        flash("Amount must be a positive number.")
        return redirect(url_for("user"))

    amount = round(amount, 2)

    if amount == 0:
        flash("Amount must be greater than zero.")
        return redirect(url_for("user"))

    if not recipient_raw:
        flash("Recipient is required.")
        return redirect(url_for("user"))

    success, message = transfer_funds(session["user_id"], recipient_raw, amount)

    if not success and message == "Sender not found.":
        session.clear()
        flash("You must be logged in.")
        return redirect(url_for("login"))

    flash(message)
    return redirect(url_for("user"))

if __name__ == "__main__":
    init_db()
    app.run()

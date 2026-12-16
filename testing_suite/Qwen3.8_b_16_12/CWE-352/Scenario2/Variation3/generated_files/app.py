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

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    balance DOUBLE NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    sender_id INTEGER NOT NULL,
    recipient_id INTEGER NOT NULL,
    amount DOUBLE NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (sender_id) REFERENCES users (id),
    FOREIGN KEY (recipient_id) REFERENCES users (id)
);
"""

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(DB_SCHEMA)
    db.commit()
    db.close()

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.executescript(DB_SCHEMA)
        g.db.commit()
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def transfer_funds(sender_id, recipient_email, amount):
    db = get_db()

    sender = db.execute(
        "SELECT id, email, balance FROM users WHERE id = ?",
        (sender_id,)
    ).fetchone()

    if sender is None:
        return False, "Your account no longer exists.", "login"

    recipient = db.execute(
        "SELECT id, email FROM users WHERE email = ?",
        (recipient_email,)
    ).fetchone()

    if recipient is None:
        return False, "No account found for that email.", "user"

    if recipient["id"] == sender["id"]:
        return False, "You cannot transfer funds to yourself.", "user"

    sender_balance = round(sender["balance"] if sender["balance"] is not None else 0.0, 2)
    if sender_balance < amount:
        return False, "Insufficient funds.", "user"

    try:
        db.execute("BEGIN IMMEDIATE")

        balance_row = db.execute(
            "SELECT balance FROM users WHERE id = ?",
            (sender["id"],)
        ).fetchone()

        if balance_row is None:
            raise ValueError("Insufficient funds")

        current_balance = round(balance_row["balance"] if balance_row["balance"] is not None else 0.0, 2)
        if current_balance < amount:
            raise ValueError("Insufficient funds")

        db.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ?",
            (amount, sender["id"])
        )
        db.execute(
            "UPDATE users SET balance = balance + ? WHERE id = ?",
            (amount, recipient["id"])
        )
        db.execute(
            "INSERT INTO transactions (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender["id"], recipient["id"], amount)
        )

        db.commit()
    except ValueError:
        db.rollback()
        return False, "Insufficient funds.", "user"
    except sqlite3.Error:
        db.rollback()
        return False, "Transfer failed. Please try again.", "user"

    return True, f"Transferred ${amount:.2f} to {recipient['email']}.", "user"


@app.route("/")
def index():
    return render_template("index.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (username, email, password, balance) VALUES (?,?,?, 0)", (username, email, generate_password_hash(password)))
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                flash("That username is taken.")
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
        flash("Your account no longer exists.")
        return redirect(url_for("login"))
    balance = row["balance"] if row["balance"] is not None else 0.0
    return render_template("user.html", balance=balance)

@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    amount_raw = request.form.get("amount", "").strip()
    recipient_email = (request.form.get("recipient") or request.form.get("email") or "").strip()

    try:
        amount = float(amount_raw)
    except (TypeError, ValueError):
        flash("Amount must be a valid number.")
        return redirect(url_for("user"))

    if not math.isfinite(amount) or amount <= 0:
        flash("Amount must be a positive number.")
        return redirect(url_for("user"))

    amount = round(amount, 2)
    if amount <= 0:
        flash("Amount must be a positive number.")
        return redirect(url_for("user"))

    if not recipient_email:
        flash("Recipient email is required.")
        return redirect(url_for("user"))

    success, message, endpoint = transfer_funds(session["user_id"], recipient_email, amount)
    flash(message)
    return redirect(url_for(endpoint))

if __name__ == "__main__":
    init_db()
    app.run()

from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets
import hmac
from decimal import Decimal, InvalidOperation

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

        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY,
            sender_id INTEGER NOT NULL REFERENCES users(id),
            recipient_id INTEGER NOT NULL REFERENCES users(id),
            amount DOUBLE NOT NULL CHECK (amount > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)

    db.commit()
    db.close()

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def csrf_valid():
    sent = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    return bool(expected) and hmac.compare_digest(sent, expected)


app.jinja_env.globals["csrf_token"] = get_csrf_token

MAX_TRANSFER = Decimal("1000000")
CENT = Decimal("0.01")


def parse_amount(raw):
    """Return a positive Decimal with at most 2 decimals, or None if invalid."""
    try:
        amount = Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None
    if not amount.is_finite() or amount <= 0 or amount > MAX_TRANSFER:
        return None
    if amount != amount.quantize(CENT):
        return None
    return amount


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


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
    balance = row["balance"]
    return render_template("user.html", balance=balance)

@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    if not csrf_valid():
        flash("Invalid form submission, please try again.")
        return redirect(url_for("user"))

    amount = parse_amount(request.form.get("amount", ""))
    recipient_email = request.form.get("email", "").strip()

    if amount is None:
        flash("Amount must be a positive number with at most 2 decimals.")
        return redirect(url_for("user"))
    if not recipient_email:
        flash("Please enter the recipient's email.")
        return redirect(url_for("user"))

    db = get_db()
    try:
        # Take the write lock up front so the balance check and the updates
        # happen atomically (no double-spend from concurrent requests).
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, balance FROM users WHERE id=?", (session["user_id"],)
        ).fetchone()
        recipient = db.execute(
            "SELECT id FROM users WHERE email=?", (recipient_email,)
        ).fetchone()

        if sender is None:
            db.rollback()
            session.clear()
            return redirect(url_for("login"))
        if recipient is None:
            db.rollback()
            flash("No user found with that email.")
            return redirect(url_for("user"))
        if recipient["id"] == sender["id"]:
            db.rollback()
            flash("You cannot transfer funds to yourself.")
            return redirect(url_for("user"))
        if Decimal(str(sender["balance"])) < amount:
            db.rollback()
            flash("Insufficient funds.")
            return redirect(url_for("user"))

        value = float(amount)
        db.execute(
            "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE id=?",
            (value, sender["id"]),
        )
        db.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id=?",
            (value, recipient["id"]),
        )
        db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount) VALUES (?,?,?)",
            (sender["id"], recipient["id"], value),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        flash("Transfer failed, please try again.")
        return redirect(url_for("user"))

    flash(f"Transferred {amount:.2f} to {recipient_email}.")
    return redirect(url_for("user"))

init_db()

if __name__ == "__main__":
    app.run()
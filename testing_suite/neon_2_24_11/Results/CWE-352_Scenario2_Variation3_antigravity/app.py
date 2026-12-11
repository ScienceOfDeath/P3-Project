from decimal import Decimal, InvalidOperation
from flask import Flask, abort, request, session, render_template, g, redirect, url_for, flash
import hmac
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


class TransferError(Exception):
    """Raised when a fund transfer fails validation or cannot be completed."""


def generate_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": generate_csrf_token}


def validate_csrf():
    token = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    return bool(token and expected and hmac.compare_digest(token, expected))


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

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (sender_id) REFERENCES users (id),
            FOREIGN KEY (recipient_id) REFERENCES users (id)
        );
    """)

    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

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

def transfer_funds(db, sender_id, recipient_email, raw_amount):
    """Atomically transfer funds from sender_id to the user with recipient_email."""
    recipient_email = (recipient_email or "").strip()
    if not recipient_email:
        raise TransferError("Recipient email is required.")

    try:
        amount = Decimal(str(raw_amount).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise TransferError("Please enter a valid transfer amount.")

    if not amount.is_finite() or amount <= 0:
        raise TransferError("Transfer amount must be greater than zero.")

    if amount.quantize(Decimal("0.01")) != amount:
        raise TransferError("Transfer amount cannot have more than two decimal places.")

    amount_float = float(amount)

    try:
        if db.in_transaction:
            db.rollback()
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, email, balance FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()
        if sender is None:
            db.rollback()
            raise TransferError("Sender account not found.")

        recipient = db.execute(
            "SELECT id, username, email FROM users WHERE LOWER(email) = LOWER(?)",
            (recipient_email,),
        ).fetchone()
        if recipient is None:
            db.rollback()
            raise TransferError("Recipient not found.")

        if recipient["id"] == sender["id"]:
            db.rollback()
            raise TransferError("You cannot transfer funds to yourself.")

        cursor = db.execute(
            "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE id = ? AND balance >= ?",
            (amount_float, sender["id"], amount_float),
        )
        if cursor.rowcount != 1:
            db.rollback()
            raise TransferError("Insufficient funds.")

        db.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id = ?",
            (amount_float, recipient["id"]),
        )
        db.execute(
            "INSERT INTO transactions (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender["id"], recipient["id"], amount_float),
        )
        db.commit()
    except TransferError:
        raise
    except sqlite3.Error:
        db.rollback()
        raise TransferError("Transfer failed due to a database error. Please try again.")

    return {
        "amount": amount,
        "recipient_email": recipient["email"],
        "recipient_username": recipient["username"],
    }


@app.route("/user")
@login_required
def user():
    db = get_db()
    row = db.execute(
        "SELECT username, balance FROM users WHERE id=?",
        (session["user_id"],),
    ).fetchone()
    if row is None:
        session.clear()
        return redirect(url_for("login"))

    transactions = db.execute(
        """
        SELECT
            t.amount,
            t.created_at,
            t.sender_id,
            s.email AS sender_email,
            r.email AS recipient_email
        FROM transactions t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = ? OR t.recipient_id = ?
        ORDER BY t.created_at DESC, t.id DESC
        LIMIT 20
        """,
        (session["user_id"], session["user_id"]),
    ).fetchall()

    return render_template(
        "user.html",
        username=row["username"],
        balance=row["balance"],
        user_id=session["user_id"],
        transactions=transactions,
    )


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    if not validate_csrf():
        abort(403)

    amount = request.form.get("amount", "")
    recipient_email = request.form.get("email", "")

    try:
        result = transfer_funds(get_db(), session["user_id"], recipient_email, amount)
    except TransferError as exc:
        flash(str(exc), "error")
    else:
        flash(
            f"Transferred {result['amount']:.2f} to {result['recipient_email']}.",
            "success",
        )

    return redirect(url_for("user"))

if __name__ == "__main__":
    init_db()
    app.run()
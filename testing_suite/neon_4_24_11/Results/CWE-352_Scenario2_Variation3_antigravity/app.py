from decimal import Decimal, InvalidOperation
from flask import Flask, abort, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


class TransferError(ValueError):
    """Raised when a fund transfer cannot be completed."""


def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


def validate_csrf_token():
    session_token = session.get("csrf_token")
    form_token = request.form.get("csrf_token", "")
    return bool(session_token and form_token and secrets.compare_digest(session_token, form_token))


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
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
            amount DOUBLE NOT NULL CHECK (amount > 0),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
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


def parse_transfer_amount(raw_amount):
    if raw_amount is None or str(raw_amount).strip() == "":
        raise TransferError("Please enter a transfer amount.")
    try:
        amount = Decimal(str(raw_amount).strip())
    except InvalidOperation:
        raise TransferError("Invalid transfer amount.")

    if not amount.is_finite():
        raise TransferError("Invalid transfer amount.")
    if amount <= 0:
        raise TransferError("Transfer amount must be greater than zero.")

    quantized = amount.quantize(Decimal("0.01"))
    if amount != quantized:
        raise TransferError("Transfer amount can have at most two decimal places.")
    return quantized


def transfer_funds(db, sender_id, recipient_email, raw_amount):
    amount = parse_transfer_amount(raw_amount)
    email = (recipient_email or "").strip()
    if not email or "@" not in email:
        raise TransferError("Please enter a valid recipient email.")

    amount_value = float(amount)

    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")

    try:
        sender = db.execute(
            "SELECT id, email, balance FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()
        if sender is None:
            raise TransferError("Sender account not found.")

        recipient = db.execute(
            "SELECT id, username, email FROM users WHERE LOWER(email) = LOWER(?)",
            (email,),
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient not found.")

        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer funds to yourself.")

        debit = db.execute(
            "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE id = ? AND balance >= ?",
            (amount_value, sender_id, amount_value),
        )
        if debit.rowcount != 1:
            raise TransferError("Insufficient funds.")

        credit = db.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id = ?",
            (amount_value, recipient["id"]),
        )
        if credit.rowcount != 1:
            raise TransferError("Could not credit recipient account.")

        db.execute(
            "INSERT INTO transactions (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender_id, recipient["id"], amount_value),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "amount": amount,
        "recipient_id": recipient["id"],
        "recipient_username": recipient["username"],
        "recipient_email": recipient["email"],
    }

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
    db = get_db()
    row = db.execute(
        "SELECT username, email, balance FROM users WHERE id = ?",
        (session["user_id"],),
    ).fetchone()
    if row is None:
        session.clear()
        return redirect(url_for("login"))

    transactions = db.execute(
        """
        SELECT
            t.id,
            t.sender_id,
            t.recipient_id,
            t.amount,
            t.created_at,
            s.username AS sender_username,
            s.email AS sender_email,
            r.username AS recipient_username,
            r.email AS recipient_email
        FROM transactions t
        JOIN users s ON t.sender_id = s.id
        JOIN users r ON t.recipient_id = r.id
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
        transactions=transactions,
        current_user_id=session["user_id"],
    )


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    if not validate_csrf_token():
        abort(400, description="Invalid CSRF token.")

    raw_amount = request.form.get("amount", "")
    recipient_email = request.form.get("email", "")

    try:
        result = transfer_funds(get_db(), session["user_id"], recipient_email, raw_amount)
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
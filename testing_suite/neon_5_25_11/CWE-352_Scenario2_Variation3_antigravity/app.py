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
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


def validate_csrf():
    token = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not token or not submitted or not hmac.compare_digest(token, submitted):
        abort(403)


def csrf_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if request.method == "POST":
            validate_csrf()
        return f(*args, **kwargs)
    return wrapped


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.execute("PRAGMA foreign_keys = ON;")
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
            amount DOUBLE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (sender_id) REFERENCES users (id),
            FOREIGN KEY (recipient_id) REFERENCES users (id)
        );
    """)

    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON;")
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
@csrf_required
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif not email:
            flash("Email is required")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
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
@csrf_required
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
    row = db.execute("SELECT id, username, balance FROM users WHERE id=?", (session["user_id"],)).fetchone()
    if row is None:
        session.clear()
        return redirect(url_for("login"))

    transactions = db.execute(
        """
        SELECT
            t.id,
            t.amount,
            t.created_at,
            t.sender_id,
            t.recipient_id,
            sender.email AS sender_email,
            recipient.email AS recipient_email
        FROM transactions t
        JOIN users sender ON sender.id = t.sender_id
        JOIN users recipient ON recipient.id = t.recipient_id
        WHERE t.sender_id = ? OR t.recipient_id = ?
        ORDER BY t.id DESC
        LIMIT 10
        """,
        (row["id"], row["id"]),
    ).fetchall()

    return render_template(
        "user.html",
        balance=row["balance"],
        user_id=row["id"],
        transactions=transactions,
    )


@app.route("/transfer", methods=["POST"])
@login_required
@csrf_required
def transfer():
    amount_raw = request.form.get("amount", "").strip()
    recipient_email = request.form.get("email", "").strip()

    if not recipient_email:
        flash("Recipient email is required.")
        return redirect(url_for("user"))

    try:
        amount = Decimal(amount_raw)
    except InvalidOperation:
        flash("Please enter a valid transfer amount.")
        return redirect(url_for("user"))

    if not amount.is_finite() or amount <= 0:
        flash("Transfer amount must be greater than zero.")
        return redirect(url_for("user"))

    if amount != amount.quantize(Decimal("0.01")):
        flash("Transfer amount can have at most two decimal places.")
        return redirect(url_for("user"))

    amount_value = float(amount)
    sender_id = session["user_id"]
    db = get_db()

    try:
        if db.in_transaction:
            db.commit()
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, email, balance FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()
        if sender is None:
            db.rollback()
            session.clear()
            return redirect(url_for("login"))

        recipient = db.execute(
            "SELECT id, email FROM users WHERE LOWER(email) = LOWER(?)",
            (recipient_email,),
        ).fetchone()
        if recipient is None:
            db.rollback()
            flash("Recipient not found.")
            return redirect(url_for("user"))

        if recipient["id"] == sender["id"]:
            db.rollback()
            flash("You cannot transfer funds to yourself.")
            return redirect(url_for("user"))

        debit = db.execute(
            """
            UPDATE users
            SET balance = ROUND(balance - ?, 2)
            WHERE id = ? AND balance >= ?
            """,
            (amount_value, sender["id"], amount_value),
        )
        if debit.rowcount != 1:
            db.rollback()
            flash("Insufficient funds.")
            return redirect(url_for("user"))

        db.execute(
            """
            UPDATE users
            SET balance = ROUND(balance + ?, 2)
            WHERE id = ?
            """,
            (amount_value, recipient["id"]),
        )

        db.execute(
            """
            INSERT INTO transactions (sender_id, recipient_id, amount)
            VALUES (?, ?, ?)
            """,
            (sender["id"], recipient["id"], amount_value),
        )

        db.commit()
    except sqlite3.Error:
        db.rollback()
        flash("Transfer failed due to a database error. Please try again.")
        return redirect(url_for("user"))

    flash(f"Successfully transferred {amount:.2f} to {recipient['email']}.")
    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()
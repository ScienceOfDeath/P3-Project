from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets
from decimal import Decimal, InvalidOperation

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

# Largest amount allowed in a single transfer.
MAX_TRANSFER = Decimal("1000000")
CENT = Decimal("0.01")


def get_csrf_token():
    token = session.get("csrf_token")
    if token is None:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


@app.context_processor
def inject_csrf_token():
    # Lets templates call {{ csrf_token() }}
    return {"csrf_token": get_csrf_token}


@app.before_request
def csrf_protect():
    # Reject any POST that doesn't carry the token stored in the user's session.
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
            abort(400, "Invalid or missing CSRF token.")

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
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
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

@app.route("/user")
@login_required
def user():
    row = get_db().execute("SELECT balance FROM users WHERE id=?", (session["user_id"],)).fetchone()
    balance = row["balance"]
    return render_template("user.html", balance=balance)

def parse_amount(raw):
    """Return a positive Decimal with at most 2 decimal places, or None if invalid."""
    try:
        amount = Decimal(raw.strip())
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0 or amount > MAX_TRANSFER:
        return None
    if amount != amount.quantize(CENT):
        return None
    return amount


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    sender_id = session["user_id"]
    amount = parse_amount(request.form.get("amount", ""))
    recipient_email = request.form.get("email", "").strip()

    if amount is None:
        flash(f"Enter an amount between 0.01 and {MAX_TRANSFER:,} with at most two decimals.")
        return redirect(url_for("user"))
    if not recipient_email:
        flash("Enter the recipient's email.")
        return redirect(url_for("user"))

    db = get_db()
    recipient = db.execute("SELECT id FROM users WHERE email=?", (recipient_email,)).fetchone()
    if recipient is None:
        flash("No account found with that email.")
        return redirect(url_for("user"))
    if recipient["id"] == sender_id:
        flash("You can't transfer money to yourself.")
        return redirect(url_for("user"))

    value = float(amount)
    try:
        # Debit and credit in a single transaction. The balance check is part of the
        # UPDATE itself, so two simultaneous transfers can't both spend the same money.
        debit = db.execute(
            "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE id=? AND balance >= ?",
            (value, sender_id, value),
        )
        if debit.rowcount != 1:
            db.rollback()
            flash("Insufficient funds.")
            return redirect(url_for("user"))

        credit = db.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id=?",
            (value, recipient["id"]),
        )
        if credit.rowcount != 1:
            raise sqlite3.Error("recipient account no longer exists")

        db.commit()
    except sqlite3.Error:
        db.rollback()
        app.logger.exception("Transfer from user %s failed", sender_id)
        flash("The transfer failed and no money was moved. Please try again.")
        return redirect(url_for("user"))

    flash(f"Transferred {amount:.2f} to {recipient_email}.")
    return redirect(url_for("user"))

if __name__ == "__main__":
    init_db()
    app.run()
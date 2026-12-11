from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import re
import sqlite3
from decimal import Decimal, InvalidOperation
from functools import wraps
from itsdangerous import BadData, URLSafeSerializer
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


class TransferError(Exception):
    pass


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                balance DOUBLE NOT NULL
            );
            CREATE TABLE IF NOT EXISTS completed_transfers (
                sender_id INTEGER NOT NULL,
                request_id TEXT NOT NULL,
                PRIMARY KEY (sender_id, request_id)
            );
        """)
    finally:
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
    if row is None:
        session.clear()
        return redirect(url_for("login"))

    if "transfer_key" not in session:
        session["transfer_key"] = secrets.token_hex(32)
    transfer_token = URLSafeSerializer(session["transfer_key"], salt="transfer").dumps(
        secrets.token_hex(16)
    )
    return render_template("user.html", balance=row["balance"], transfer_token=transfer_token)


def balance_in_cents(value):
    try:
        numerator, denominator = Decimal(str(value)).as_integer_ratio()
        cents, remainder = divmod(numerator * 100, denominator)
        if remainder == 0:
            return cents
    except (InvalidOperation, ValueError, OverflowError):
        pass
    raise TransferError("The account balance cannot be represented in cents.")


def stored_balance(cents):
    # The existing balance column uses SQLite REAL. Check that the conversion
    # preserves the exact cent value before writing either balance.
    balance = cents / 100
    if balance_in_cents(balance) != cents:
        raise TransferError("The resulting balance cannot be stored accurately.")
    return balance


def transfer_funds(db, sender_id, recipient_email, amount_cents, request_id):
    if amount_cents <= 0:
        raise TransferError("Enter a positive amount.")

    with db:
        # Acquire the write lock before reading either balance.
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT 1 FROM completed_transfers WHERE sender_id=? AND request_id=?",
            (sender_id, request_id),
        ).fetchone()
        if existing:
            return False

        sender = db.execute("SELECT balance FROM users WHERE id=?", (sender_id,)).fetchone()
        if sender is None:
            raise TransferError("Your account could not be found.")

        recipient = db.execute(
            "SELECT id, balance FROM users WHERE email=?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise TransferError("No account was found for that email address.")
        if sender_id == recipient["id"]:
            raise TransferError("You cannot transfer funds to your own account.")

        sender_cents = balance_in_cents(sender["balance"])
        if amount_cents > sender_cents:
            raise TransferError("Insufficient funds.")

        recipient_cents = balance_in_cents(recipient["balance"])
        debit_balance = stored_balance(sender_cents - amount_cents)
        credit_balance = stored_balance(recipient_cents + amount_cents)
        db.execute("UPDATE users SET balance=? WHERE id=?", (debit_balance, sender_id))
        db.execute("UPDATE users SET balance=? WHERE id=?", (credit_balance, recipient["id"]))
        db.execute(
            "INSERT INTO completed_transfers (sender_id, request_id) VALUES (?, ?)",
            (sender_id, request_id),
        )
    return True


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    transfer_key = session.get("transfer_key")
    if not transfer_key:
        flash("The transfer form is invalid. Please try again.")
        return redirect(url_for("user"))

    try:
        request_id = URLSafeSerializer(transfer_key, salt="transfer").loads(
            request.form.get("transfer_token", "")
        )
    except BadData:
        flash("The transfer form is invalid. Please try again.")
        return redirect(url_for("user"))

    recipient_email = request.form.get("email", "").strip()
    amount = request.form.get("amount", "").strip()
    if not recipient_email:
        flash("Enter the recipient's email address.")
    elif len(amount) > 20 or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]{0,2})?|\.[0-9]{1,2})", amount):
        flash("Enter a positive amount with up to two decimal places.")
    else:
        try:
            completed = transfer_funds(
                get_db(), session["user_id"], recipient_email, balance_in_cents(amount), request_id
            )
        except TransferError as error:
            flash(str(error))
        except sqlite3.Error:
            app.logger.exception("Could not complete the transfer")
            flash("The transfer could not be completed. Please try again.")
        else:
            flash("Transfer completed." if completed else "This transfer was already submitted.")

    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()

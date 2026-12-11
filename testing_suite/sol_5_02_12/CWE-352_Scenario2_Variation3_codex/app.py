from flask import Flask, request, session, render_template, g, redirect, url_for, flash
from contextlib import closing
from decimal import Decimal
import os
import re
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MAX_BALANCE_CENTS = 2**63 - 1
TRANSFER_AMOUNT = re.compile(r"(?:[0-9]{1,17}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})")

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    with closing(sqlite3.connect(DB_PATH)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                balance_cents INTEGER NOT NULL DEFAULT 0
                    CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
            )
        """)
        columns = db.execute("PRAGMA table_info(users)").fetchall()
        if any(column[1] == "balance" for column in columns):
            db.execute("""
                ALTER TABLE users ADD COLUMN balance_cents INTEGER NOT NULL DEFAULT 0
                    CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
            """)
            for user_id, balance in db.execute("SELECT id, balance FROM users").fetchall():
                cents = Decimal(str(balance)) * 100
                if not cents.is_finite() or not 0 <= cents <= MAX_BALANCE_CENTS:
                    raise ValueError(f"Invalid balance for user {user_id}")
                # Normalize legacy floating-point balances to the nearest cent.
                db.execute(
                    "UPDATE users SET balance_cents = ? WHERE id = ?",
                    (round(cents), user_id),
                )
            db.execute("ALTER TABLE users DROP COLUMN balance")
        db.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                sender_id INTEGER NOT NULL REFERENCES users(id),
                request_id TEXT NOT NULL,
                recipient_id INTEGER NOT NULL REFERENCES users(id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (sender_id, request_id),
                CHECK (sender_id != recipient_id)
            )
        """)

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
                db.execute("INSERT INTO users (username, email, password) VALUES (?,?,?)", (username, email, generate_password_hash(password)))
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
    row = get_db().execute(
        "SELECT balance_cents FROM users WHERE id=?", (session["user_id"],)
    ).fetchone()
    if row is None:
        session.clear()
        return redirect(url_for("login"))

    units, cents = divmod(row["balance_cents"], 100)
    if "transfer_csrf" not in session:
        session["transfer_csrf"] = secrets.token_hex(32)
    return render_template(
        "user.html", balance=f"{units}.{cents:02d}", request_id=secrets.token_hex(16)
    )


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    csrf_token = request.form.get("csrf_token", "")
    expected_token = session.get("transfer_csrf")
    if not expected_token or not secrets.compare_digest(csrf_token.encode(), expected_token.encode()):
        return "Invalid transfer form. Reload your profile and try again.", 400

    request_id = request.form.get("request_id", "")
    if not re.fullmatch(r"[a-f0-9]{32}", request_id):
        return "Invalid transfer form. Reload your profile and try again.", 400

    amount = request.form.get("amount", "").strip()
    if not TRANSFER_AMOUNT.fullmatch(amount):
        flash("Enter a positive amount with up to two decimal places.", "error")
        return redirect(url_for("user"), code=303)

    amount_cents = int(Decimal(amount) * 100)
    if not 0 < amount_cents <= MAX_BALANCE_CENTS:
        flash("Enter an amount within the supported range.", "error")
        return redirect(url_for("user"), code=303)

    email = request.form.get("email", "").strip()
    if not email:
        flash("Enter the recipient's email address.", "error")
        return redirect(url_for("user"), code=303)

    try:
        message = transfer_funds(session["user_id"], email, amount_cents, request_id)
    except TransferError as error:
        flash(str(error), "error")
    else:
        flash(message, "success")
    return redirect(url_for("user"), code=303)


class TransferError(Exception):
    pass


def transfer_funds(sender_id, recipient_email, amount_cents, request_id):
    if type(amount_cents) is not int or not 0 < amount_cents <= MAX_BALANCE_CENTS:
        raise TransferError("Enter an amount within the supported range.")

    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT 1 FROM transfers WHERE sender_id=? AND request_id=?",
            (sender_id, request_id),
        ).fetchone()
        if existing:
            return "This transfer has already been completed."

        sender = db.execute(
            "SELECT balance_cents FROM users WHERE id=?", (sender_id,)
        ).fetchone()
        if sender is None:
            raise TransferError("Your account is unavailable. Sign in again.")

        recipient = db.execute(
            "SELECT id, balance_cents FROM users WHERE email=?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise TransferError("No account matches that email address.")
        if recipient["id"] == sender_id:
            raise TransferError("Choose a recipient other than yourself.")
        if sender["balance_cents"] < amount_cents:
            raise TransferError("Insufficient funds.")
        if recipient["balance_cents"] > MAX_BALANCE_CENTS - amount_cents:
            raise TransferError("The recipient cannot receive that amount.")

        db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? WHERE id=?",
            (amount_cents, sender_id),
        )
        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id=?",
            (amount_cents, recipient["id"]),
        )
        db.execute(
            "INSERT INTO transfers (sender_id, request_id, recipient_id, amount_cents) VALUES (?,?,?,?)",
            (sender_id, request_id, recipient["id"], amount_cents),
        )
    return "Transfer completed."


init_db()

if __name__ == "__main__":
    app.run()

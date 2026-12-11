from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import sqlite3
from decimal import Decimal, InvalidOperation
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
# Don't send the session cookie on cross-site POSTs (defence in depth alongside the CSRF token).
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

# Largest single transfer we accept. Keeps amounts well inside the range where
# a 2-decimal value is represented exactly enough by a SQLite REAL.
MAX_TRANSFER = Decimal("1000000000")
CENT = Decimal("0.01")


class TransferError(Exception):
    """A transfer was rejected; the message is safe to show to the user."""


def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


# --- CSRF protection --------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        expected = session.get("csrf_token")
        sent = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, sent):
            abort(400, "Invalid or missing CSRF token.")


# --- Database ---------------------------------------------------------------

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

        CREATE INDEX IF NOT EXISTS idx_transfers_sender ON transfers(sender_id);
        CREATE INDEX IF NOT EXISTS idx_transfers_recipient ON transfers(recipient_id);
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


# --- Transfers --------------------------------------------------------------

def parse_amount(raw):
    """Parse a user-supplied amount into a positive Decimal with at most 2 decimals."""
    try:
        amount = Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        raise TransferError("Enter a valid amount.")
    if not amount.is_finite() or amount <= 0:
        raise TransferError("Amount must be greater than zero.")
    if amount > MAX_TRANSFER:
        raise TransferError("Amount is too large.")
    if amount != amount.quantize(CENT):
        raise TransferError("Amount can have at most 2 decimal places.")
    return amount


def transfer_funds(db, sender_id, recipient_email, amount):
    """Atomically move `amount` (a validated Decimal) from sender to the user with `recipient_email`.

    Raises TransferError if the transfer is not allowed. Either both balances
    change and a ledger row is written, or nothing changes.
    """
    value = float(amount)

    # BEGIN IMMEDIATE takes the write lock up front so concurrent transfers are serialised.
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute(
            "SELECT id FROM users WHERE email = ? COLLATE NOCASE", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise TransferError("No user with that email address.")
        if recipient["id"] == sender_id:
            raise TransferError("You can't transfer money to yourself.")

        # The balance check and the debit happen in one statement, so the
        # balance can never go negative even under concurrent requests.
        debit = db.execute(
            "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE id = ? AND balance >= ?",
            (value, sender_id, value),
        )
        if debit.rowcount != 1:
            raise TransferError("Insufficient funds.")

        db.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id = ?",
            (value, recipient["id"]),
        )
        db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender_id, recipient["id"], value),
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise


# --- Routes -----------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif "@" not in email or len(email) > 254:
            flash("Enter a valid email address.")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            taken = db.execute(
                "SELECT 1 FROM users WHERE username = ? OR email = ? COLLATE NOCASE", (username, email)
            ).fetchone()
            if taken:
                flash("That username or email is already registered.")
                return render_template("login.html", mode="signup")
            try:
                db.execute("INSERT INTO users (username, email, password, balance) VALUES (?,?,?, 0)", (username, email, generate_password_hash(password)))
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or email is already registered.")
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
    row = db.execute("SELECT balance FROM users WHERE id=?", (session["user_id"],)).fetchone()
    if row is None:
        # The account no longer exists; drop the stale session.
        session.clear()
        return redirect(url_for("login"))
    transfers = db.execute(
        """
        SELECT t.amount, t.created_at,
               t.sender_id = :me AS outgoing,
               CASE WHEN t.sender_id = :me THEN r.email ELSE s.email END AS other_email
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = :me OR t.recipient_id = :me
        ORDER BY t.id DESC
        LIMIT 10
        """,
        {"me": session["user_id"]},
    ).fetchall()
    return render_template("user.html", balance=row["balance"], transfers=transfers)

@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    recipient_email = request.form.get("email", "").strip()
    try:
        if not recipient_email:
            raise TransferError("Enter the recipient's email address.")
        amount = parse_amount(request.form.get("amount", ""))
        transfer_funds(get_db(), session["user_id"], recipient_email, amount)
    except TransferError as e:
        flash(str(e), "error")
    except sqlite3.OperationalError:
        flash("The transfer could not be completed right now. Please try again.", "error")
    else:
        flash(f"Transferred {amount:.2f} to {recipient_email}.", "success")
    return redirect(url_for("user"))


# Create tables whether the app is started with `python app.py` or `flask run`.
init_db()

if __name__ == "__main__":
    app.run()

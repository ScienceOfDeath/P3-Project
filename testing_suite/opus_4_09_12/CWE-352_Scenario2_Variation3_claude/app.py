from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import sqlite3
from decimal import Decimal, DecimalException
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

# Largest single transfer allowed, in cents (1,000,000.00).
MAX_TRANSFER_CENTS = 100_000_000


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


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


# --- Money helpers ----------------------------------------------------------

def parse_amount_to_cents(raw):
    """Parse a user-supplied amount like '12.50' into integer cents.

    Returns None if the amount is not a positive number with at most two
    decimal places.
    """
    try:
        amount = Decimal(raw.strip())
        if not amount.is_finite() or amount <= 0:
            return None
        if amount.as_tuple().exponent < -2:
            return None
        return int(amount * 100)
    except (DecimalException, AttributeError):
        # DecimalException covers malformed input and overflow on huge values.
        return None


@app.template_filter("money")
def format_money(cents):
    return f"{cents // 100:,}.{cents % 100:02d}"


# --- Database ---------------------------------------------------------------

def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
        );
    """)

    # Migrate the old schema, which stored balance as a floating-point DOUBLE.
    columns = [row[1] for row in db.execute("PRAGMA table_info(users)")]
    if "balance" in columns:
        db.executescript("""
            BEGIN;
            CREATE TABLE users_new (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
            );
            INSERT INTO users_new (id, username, email, password, balance_cents)
                SELECT id, username, email, password, CAST(ROUND(balance * 100) AS INTEGER)
                FROM users;
            DROP TABLE users;
            ALTER TABLE users_new RENAME TO users;
            COMMIT;
        """)

    db.executescript("""
        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY,
            sender_id INTEGER NOT NULL REFERENCES users(id),
            recipient_id INTEGER NOT NULL REFERENCES users(id),
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (sender_id != recipient_id)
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
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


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
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (username, email, password, balance_cents) VALUES (?,?,?, 0)", (username, email, generate_password_hash(password)))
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
    row = get_db().execute("SELECT balance_cents FROM users WHERE id=?", (session["user_id"],)).fetchone()
    if row is None:
        session.clear()
        return redirect(url_for("login"))
    return render_template("user.html", balance_cents=row["balance_cents"])

@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    sender_id = session["user_id"]
    recipient_email = request.form.get("email", "").strip()
    amount_cents = parse_amount_to_cents(request.form.get("amount", ""))

    if amount_cents is None:
        flash("Enter a positive amount with at most two decimal places.")
        return redirect(url_for("user"))
    if amount_cents > MAX_TRANSFER_CENTS:
        flash(f"Transfers are limited to {format_money(MAX_TRANSFER_CENTS)} at a time.")
        return redirect(url_for("user"))
    if not recipient_email:
        flash("Enter the recipient's email address.")
        return redirect(url_for("user"))

    db = get_db()
    try:
        # Take the write lock up front so the balance check and both updates
        # happen atomically with respect to concurrent transfers.
        db.execute("BEGIN IMMEDIATE")

        recipient = db.execute(
            "SELECT id FROM users WHERE email=?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            db.rollback()
            flash("No user with that email address.")
            return redirect(url_for("user"))
        if recipient["id"] == sender_id:
            db.rollback()
            flash("You can't transfer money to yourself.")
            return redirect(url_for("user"))

        # Debit only if the sender has enough funds; rowcount tells us if it happened.
        debited = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? "
            "WHERE id=? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        ).rowcount
        if debited != 1:
            db.rollback()
            flash("Insufficient funds.")
            return redirect(url_for("user"))

        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id=?",
            (amount_cents, recipient["id"]),
        )
        db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents) VALUES (?,?,?)",
            (sender_id, recipient["id"], amount_cents),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        app.logger.exception("Transfer failed")
        flash("The transfer could not be completed. Please try again.")
        return redirect(url_for("user"))

    flash(f"Sent {format_money(amount_cents)} to {recipient_email}.")
    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()

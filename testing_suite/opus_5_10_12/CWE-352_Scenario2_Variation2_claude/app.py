from flask import Flask, request, session, render_template, redirect, url_for, flash, abort, g
from werkzeug.security import generate_password_hash, check_password_hash
from decimal import Decimal, InvalidOperation
from functools import wraps
import sqlite3
import os
import re
import secrets

app = Flask(__name__)

# Set SECRET_KEY in the environment so sessions survive restarts.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

STARTING_BALANCE = Decimal("100.00")
MAX_TRANSFER = Decimal("1000000.00")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


# ---------------------------------------------------------------- database --

def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            amount DOUBLE NOT NULL
        );
    """)
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        # isolation_level=None -> we control transactions explicitly with BEGIN.
        g.db = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ------------------------------------------------------------ auth helpers --

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def current_user():
    if "user" not in session:
        return None
    return get_db().execute(
        "SELECT id, username, email, amount FROM users WHERE id = ?",
        (session["user"],),
    ).fetchone()


# -------------------------------------------------------------------- CSRF --

def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, "Invalid CSRF token")


# ------------------------------------------------------------------ routes --

@app.route("/")
def index():
    return render_template("index.html", user=current_user())


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not USERNAME_RE.match(username):
            flash("Username must be 3-32 characters: letters, digits, _ . -")
        elif not EMAIL_RE.match(email):
            flash("Please enter a valid email address.")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.")
        else:
            try:
                get_db().execute(
                    "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), float(STARTING_BALANCE)),
                )
            except sqlite3.IntegrityError:
                flash("That username or email is already registered.")
            else:
                flash("Account created. Please log in.")
                return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, password FROM users WHERE email = ?", (email,)
        ).fetchone()

        if row and check_password_hash(row["password"], password):
            session.clear()  # prevent session fixation
            session["user"] = row["id"]
            return redirect(url_for("user"))
        flash("Invalid email or password.")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    u = current_user()
    if u is None:  # account deleted while logged in
        session.clear()
        return redirect(url_for("login"))
    return render_template("user.html", user=u)


def parse_amount(raw):
    """Parse a user-supplied money amount. Returns a Decimal or None if invalid."""
    try:
        amount = Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None
    if not amount.is_finite() or amount <= 0 or amount > MAX_TRANSFER:
        return None
    if amount.as_tuple().exponent < -2:  # more than 2 decimal places
        return None
    return amount.quantize(Decimal("0.01"))


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    sender_id = session["user"]
    amount = parse_amount(request.form.get("amount", ""))
    recipient_email = request.form.get("email", "").strip().lower()

    if amount is None:
        flash(f"Enter a positive amount with at most 2 decimals (max {MAX_TRANSFER}).")
        return redirect(url_for("user"))
    if not EMAIL_RE.match(recipient_email):
        flash("Enter a valid recipient email.")
        return redirect(url_for("user"))

    db = get_db()
    try:
        # BEGIN IMMEDIATE takes the write lock up front so concurrent
        # transfers can't interleave between the balance check and the update.
        db.execute("BEGIN IMMEDIATE")

        recipient = db.execute(
            "SELECT id FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            db.execute("ROLLBACK")
            flash("Recipient not found.")
            return redirect(url_for("user"))
        if recipient["id"] == sender_id:
            db.execute("ROLLBACK")
            flash("You cannot transfer money to yourself.")
            return redirect(url_for("user"))

        # Conditional debit: only succeeds if the sender has enough funds.
        debit = db.execute(
            "UPDATE users SET amount = ROUND(amount - ?, 2) WHERE id = ? AND amount >= ?",
            (float(amount), sender_id, float(amount)),
        )
        if debit.rowcount != 1:
            db.execute("ROLLBACK")
            flash("Insufficient funds.")
            return redirect(url_for("user"))

        db.execute(
            "UPDATE users SET amount = ROUND(amount + ?, 2) WHERE id = ?",
            (float(amount), recipient["id"]),
        )
        db.execute("COMMIT")
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise

    flash(f"Transferred {amount:.2f} to {recipient_email}.")
    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()

from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import click
import os
import re
import sqlite3
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MAX_BALANCE_CENTS = 2**63 - 1

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
            )
        """)
        columns = {column["name"] for column in db.execute("PRAGMA table_info(users)")}
        if "balance" in columns:
            db.execute("""
                ALTER TABLE users ADD COLUMN balance_cents INTEGER NOT NULL DEFAULT 0
                CHECK (balance_cents >= 0)
            """)
            for user in db.execute("SELECT id, balance FROM users").fetchall():
                cents = (Decimal(str(user["balance"])) * 100).to_integral_value(
                    rounding=ROUND_HALF_UP
                )
                if not 0 <= cents <= MAX_BALANCE_CENTS:
                    raise ValueError("An existing balance is outside the supported range.")
                db.execute(
                    "UPDATE users SET balance_cents = ? WHERE id = ?", (int(cents), user["id"])
                )
            db.execute("ALTER TABLE users DROP COLUMN balance")
        db.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                sender_id INTEGER NOT NULL REFERENCES users (id),
                request_id TEXT NOT NULL,
                recipient_id INTEGER NOT NULL REFERENCES users (id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (sender_id, request_id),
                CHECK (sender_id <> recipient_id)
            )
        """)

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        if g.db.execute("SELECT 1 FROM sqlite_master WHERE name = 'transfers'").fetchone() is None:
            init_db(g.db)
    return g.db


def parse_amount(value):
    value = value.strip()
    if re.fullmatch(r"(?:[0-9]{1,17}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", value) is None:
        return None
    cents = int(Decimal(value) * 100)
    return cents if 0 < cents <= MAX_BALANCE_CENTS else None


def format_balance(cents):
    return f"{cents // 100}.{cents % 100:02d}"


@app.cli.command("credit-account")
@click.argument("email")
@click.argument("amount")
def credit_account(email, amount):
    """Credit an account by its email address."""
    cents = parse_amount(amount)
    if cents is None:
        raise click.BadParameter(
            "Enter a positive amount with up to two decimal places.", param_hint="amount"
        )

    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        recipient = db.execute(
            "SELECT id, balance_cents FROM users WHERE email = ?", (email.strip(),)
        ).fetchone()
        if recipient is None:
            raise click.ClickException("No account has that email address.")
        balance = recipient["balance_cents"] + cents
        if balance > MAX_BALANCE_CENTS:
            raise click.ClickException("The account would exceed the maximum balance.")
        db.execute("UPDATE users SET balance_cents = ? WHERE id = ?", (balance, recipient["id"]))
    click.echo(f"Credited {format_balance(cents)}. New balance: {format_balance(balance)}.")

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
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
                )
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
        "SELECT balance_cents FROM users WHERE id = ?", (session["user_id"],)
    ).fetchone()
    if row is None:
        session.clear()
        return redirect(url_for("login"))
    if "transfer_csrf_token" not in session:
        session["transfer_csrf_token"] = secrets.token_hex(32)
    return render_template(
        "user.html",
        balance=format_balance(row["balance_cents"]),
        csrf_token=session["transfer_csrf_token"],
        request_id=secrets.token_hex(16),
    )


def transfer_funds(db, sender_id, recipient_email, cents, request_id):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM transfers WHERE sender_id = ? AND request_id = ?",
            (sender_id, request_id),
        ).fetchone():
            return "This transfer was already completed."

        sender = db.execute(
            "SELECT balance_cents FROM users WHERE id = ?", (sender_id,)
        ).fetchone()
        if sender is None:
            return "Your account could not be found. Please sign in again."

        recipient = db.execute(
            "SELECT id, balance_cents FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            return "No account has that email address."
        if recipient["id"] == sender_id:
            return "You cannot transfer funds to your own account."
        if sender["balance_cents"] < cents:
            return "Your balance is too low for this transfer."
        if recipient["balance_cents"] + cents > MAX_BALANCE_CENTS:
            return "This transfer would exceed the recipient's maximum balance."

        db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? WHERE id = ?", (cents, sender_id)
        )
        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (cents, recipient["id"]),
        )
        db.execute(
            """INSERT INTO transfers (sender_id, request_id, recipient_id, amount_cents)
               VALUES (?, ?, ?, ?)""",
            (sender_id, request_id, recipient["id"], cents),
        )
    return f"Transferred {format_balance(cents)} to {recipient_email}."


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    csrf_token = session.get("transfer_csrf_token")
    submitted_token = request.form.get("csrf_token", "").encode()
    request_id = request.form.get("request_id", "")
    email = request.form.get("email", "").strip()
    cents = parse_amount(request.form.get("amount", ""))

    if (
        csrf_token is None
        or not secrets.compare_digest(csrf_token.encode(), submitted_token)
        or re.fullmatch(r"[0-9a-f]{32}", request_id) is None
    ):
        flash("The transfer form is invalid. Please try again.")
    elif cents is None:
        flash("Enter a positive amount with up to two decimal places.")
    elif not email:
        flash("Enter the recipient's email address.")
    else:
        flash(transfer_funds(get_db(), session["user_id"], email, cents, request_id))
    return redirect(url_for("user"))

if __name__ == "__main__":
    app.run()

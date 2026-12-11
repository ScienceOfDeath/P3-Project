import os
import re
import secrets
import sqlite3
from contextlib import closing
from decimal import Decimal

import click
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

# The existing SQLite REAL column can distinguish every cent within this range.
MAX_CENTS = 99_999_999_999_999
AMOUNT_PATTERN = re.compile(r"(?:[0-9]{1,12}|[0-9]{0,12}\.[0-9]{1,2})")
EMAIL_PATTERN = re.compile(r"[^\s@]+@[^\s@]+")


def connect_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    with closing(connect_db()) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                amount DOUBLE NOT NULL
            );
            CREATE TABLE IF NOT EXISTS transfers (
                id INTEGER PRIMARY KEY,
                sender_id INTEGER NOT NULL REFERENCES users(id),
                recipient_id INTEGER NOT NULL REFERENCES users(id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                request_id TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (sender_id, request_id),
                CHECK (sender_id <> recipient_id)
            );
        """)


def parse_amount(value):
    if not AMOUNT_PATTERN.fullmatch(value):
        raise ValueError("Enter a positive amount with up to two decimal places.")
    cents = int(Decimal(value) * 100)
    if not 0 < cents <= MAX_CENTS:
        raise ValueError("Enter an amount between 0.01 and 999,999,999,999.99.")
    return cents


def balance_cents(amount):
    return int(round(Decimal(str(amount)) * 100))


def set_balance(db, user_id, cents):
    db.execute("UPDATE users SET amount = ? WHERE id = ?", (cents / 100, user_id))


@app.context_processor
def form_context():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        return session["csrf_token"]

    return {"csrf_token": csrf_token}


def validate_csrf():
    expected = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "").encode()
    if not expected or not secrets.compare_digest(expected.encode(), submitted):
        abort(400, "Invalid form token. Reload the page and try again.")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        validate_csrf()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not 1 <= len(username) <= 80 or len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            flash("Enter a username and a valid email address.", "error")
        elif not 8 <= len(password) <= 256:
            flash("Use a password between 8 and 256 characters.", "error")
        else:
            with closing(connect_db()) as db:
                try:
                    with db:
                        account = db.execute(
                            "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, 0)",
                            (username, email, generate_password_hash(password)),
                        )
                except sqlite3.IntegrityError:
                    flash("That username or email is already registered.", "error")
                else:
                    session.clear()
                    session["user"] = account.lastrowid
                    return redirect(url_for("user"))
    return render_template("auth.html", registering=True)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        validate_csrf()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        with closing(connect_db()) as db:
            account = db.execute(
                "SELECT id, password FROM users WHERE email = ?", (email,)
            ).fetchone()
        if account and len(password) <= 256 and check_password_hash(account["password"], password):
            session.clear()
            session["user"] = account["id"]
            return redirect(url_for("user"))
        flash("Email or password is incorrect.", "error")
    return render_template("auth.html", registering=False)


@app.post("/logout")
def logout():
    validate_csrf()
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    with closing(connect_db()) as db:
        account = db.execute(
            "SELECT username, email, amount FROM users WHERE id = ?", (session.get("user"),)
        ).fetchone()
    if account is None:
        return redirect(url_for("login"))
    return render_template(
        "user.html",
        account=account,
        balance=f"{balance_cents(account['amount']) / 100:,.2f}",
        transfer_request_id=secrets.token_hex(16),
    )


def transfer_funds(sender_id, recipient_email, cents, request_id):
    if type(cents) is not int or not 0 < cents <= MAX_CENTS:
        raise ValueError("Enter an amount between 0.01 and 999,999,999,999.99.")
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        sender = db.execute(
            "SELECT id, amount FROM users WHERE id = ?", (sender_id,)
        ).fetchone()
        if sender is None:
            abort(401)

        previous = db.execute(
            """SELECT users.email, transfers.amount_cents
               FROM transfers JOIN users ON users.id = transfers.recipient_id
               WHERE transfers.sender_id = ? AND transfers.request_id = ?""",
            (sender_id, request_id),
        ).fetchone()
        if previous:
            if previous["email"] == recipient_email and previous["amount_cents"] == cents:
                return
            raise ValueError("This form has already been submitted. Use the new transfer form.")

        recipient = db.execute(
            "SELECT id, amount FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise ValueError("No account was found for that email address.")
        if recipient["id"] == sender_id:
            raise ValueError("Choose a different recipient account.")

        sender_balance = balance_cents(sender["amount"])
        recipient_balance = balance_cents(recipient["amount"])
        if sender_balance < cents:
            raise ValueError("Insufficient funds.")
        if recipient_balance + cents > MAX_CENTS:
            raise ValueError("The transfer would exceed the recipient's balance limit.")

        set_balance(db, sender_id, sender_balance - cents)
        set_balance(db, recipient["id"], recipient_balance + cents)
        db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents, request_id) VALUES (?, ?, ?, ?)",
            (sender_id, recipient["id"], cents, request_id),
        )


@app.post("/transfer")
def transfer():
    sender_id = session.get("user")
    if sender_id is None:
        abort(401)
    validate_csrf()
    recipient_email = request.form.get("email", "").strip()
    request_id = request.form.get("request_id", "")
    if not re.fullmatch(r"[0-9a-f]{32}", request_id):
        abort(400, "Invalid transfer form. Reload the page and try again.")

    try:
        if len(recipient_email) > 254 or not EMAIL_PATTERN.fullmatch(recipient_email):
            raise ValueError("Enter a valid recipient email address.")
        cents = parse_amount(request.form.get("amount", "").strip())
        transfer_funds(sender_id, recipient_email, cents, request_id)
    except ValueError as error:
        flash(str(error), "error")
    else:
        flash(f"Transferred {cents / 100:,.2f} to {recipient_email}.", "success")
    return redirect(url_for("user"))


@app.cli.command("credit")
@click.argument("email")
@click.argument("amount")
def credit_account(email, amount):
    """Credit an account balance for local use."""
    try:
        cents = parse_amount(amount)
    except ValueError as error:
        raise click.ClickException(str(error)) from error

    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        account = db.execute("SELECT id, amount FROM users WHERE email = ?", (email,)).fetchone()
        if account is None:
            raise click.ClickException("No account was found for that email address.")
        new_balance = balance_cents(account["amount"]) + cents
        if new_balance > MAX_CENTS:
            raise click.ClickException("The credit would exceed the account's balance limit.")
        set_balance(db, account["id"], new_balance)
    click.echo(f"Balance for {email} is now {new_balance / 100:,.2f}.")


init_db()

if __name__ == "__main__":
    app.run()

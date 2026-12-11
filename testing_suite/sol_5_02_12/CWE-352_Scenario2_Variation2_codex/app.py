import os
import re
import secrets
import sqlite3
from decimal import Decimal

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MAX_BALANCE = 2**63 - 1
USERS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        email TEXT COLLATE NOCASE UNIQUE NOT NULL,
        password TEXT NOT NULL,
        balance_cents INTEGER NOT NULL
            CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
    )
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def parse_amount(value):
    if not re.fullmatch(r"[0-9]{1,17}(\.[0-9]{1,2})?", value):
        raise ValueError("Enter an unsigned amount with at most two decimal places.")
    whole, _, fraction = value.partition(".")
    cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
    if cents > MAX_BALANCE:
        raise ValueError("That amount exceeds the supported balance limit.")
    return cents


def positive_amount(value):
    cents = parse_amount(value)
    if cents == 0:
        raise ValueError("Enter an amount greater than zero.")
    return cents


def init_db():
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        columns = db.execute("PRAGMA table_info(users)").fetchall()
        if any(column["name"] == "amount" for column in columns):
            db.execute("ALTER TABLE users RENAME TO users_legacy")
            db.execute(USERS_SCHEMA)
            for user in db.execute("SELECT * FROM users_legacy"):
                balance = format(Decimal(str(user["amount"])), "f")
                db.execute(
                    """
                    INSERT INTO users (id, username, email, password, balance_cents)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (user["id"], user["username"], user["email"], user["password"],
                     parse_amount(balance)),
                )
            db.execute("DROP TABLE users_legacy")
        else:
            db.execute(USERS_SCHEMA)
        db.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                sender_id INTEGER NOT NULL REFERENCES users(id),
                recipient_id INTEGER NOT NULL REFERENCES users(id),
                request_id TEXT NOT NULL,
                amount_cents INTEGER NOT NULL
                    CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
                PRIMARY KEY (sender_id, request_id),
                CHECK (sender_id != recipient_id)
            )
        """)


@app.cli.command("init-db")
def init_db_command():
    init_db()
    click.echo("Database initialized.")


@app.cli.command("credit")
@click.argument("email")
@click.argument("amount")
def credit_command(email, amount):
    """Add funds to a local account."""
    try:
        cents = positive_amount(amount)
    except ValueError as error:
        raise click.ClickException(str(error)) from error

    init_db()
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        account = db.execute(
            "SELECT id, balance_cents FROM users WHERE email = ?", (email.strip().lower(),)
        ).fetchone()
        if account is None:
            raise click.ClickException("Account not found.")
        if account["balance_cents"] > MAX_BALANCE - cents:
            raise click.ClickException("That credit would exceed the balance limit.")
        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (cents, account["id"]),
        )
    click.echo("Account credited.")


@app.context_processor
def form_context():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return {"csrf_token": session["csrf_token"]}


@app.before_request
def validate_form_submission():
    if request.method == "POST" and request.endpoint is not None:
        if request.endpoint == "transfer" and session.get("user") is None:
            abort(401)
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not supplied.isascii() or not secrets.compare_digest(expected, supplied):
            abort(400, "Invalid form token. Reload the page and try again.")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("auth.html", registering=True)

    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    if not 1 <= len(username) <= 80 or not 1 <= len(email) <= 254 or not re.fullmatch(
        r"[^@\s]+@[^@\s]+", email
    ) or not 8 <= len(password) <= 256:
        flash("Enter a username, a valid email address, and a password of 8 to 256 characters.")
        return render_template("auth.html", registering=True), 400

    db = get_db()
    try:
        with db:
            cursor = db.execute(
                "INSERT INTO users (username, email, password, balance_cents) VALUES (?, ?, ?, 0)",
                (username, email, generate_password_hash(password)),
            )
    except sqlite3.IntegrityError:
        flash("That username or email address is already registered.")
        return render_template("auth.html", registering=True), 409

    session.clear()
    session["user"] = cursor.lastrowid
    return redirect(url_for("user"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("auth.html", registering=False)

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    account = get_db().execute(
        "SELECT id, password FROM users WHERE email = ?", (email,)
    ).fetchone()
    if not account or len(password) > 256 or not check_password_hash(account["password"], password):
        flash("The email address or password is incorrect.")
        return render_template("auth.html", registering=False), 401

    session.clear()
    session["user"] = account["id"]
    return redirect(url_for("user"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    account = get_db().execute(
        "SELECT username, balance_cents FROM users WHERE id = ?", (session.get("user"),)
    ).fetchone()
    if account is None:
        session.pop("user", None)
        return redirect(url_for("login"))

    whole, cents = divmod(account["balance_cents"], 100)
    return render_template(
        "user.html",
        username=account["username"],
        balance=f"{whole:,}.{cents:02d}",
        request_id=secrets.token_hex(16),
    )


def transfer_funds(sender_id, recipient_email, amount_cents, request_id):
    if type(amount_cents) is not int or not 1 <= amount_cents <= MAX_BALANCE:
        raise ValueError("Enter a positive amount within the supported balance limit.")

    db = get_db()
    with db:
        # Reserve the write lock before reading either balance.
        db.execute("BEGIN IMMEDIATE")
        sender = db.execute(
            "SELECT balance_cents FROM users WHERE id = ?", (sender_id,)
        ).fetchone()
        if sender is None:
            abort(401)

        recipient = db.execute(
            "SELECT id, balance_cents FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise ValueError("Recipient account not found.")
        if recipient["id"] == sender_id:
            raise ValueError("Choose a recipient other than your own account.")

        previous = db.execute(
            "SELECT recipient_id, amount_cents FROM transfers WHERE sender_id = ? AND request_id = ?",
            (sender_id, request_id),
        ).fetchone()
        if previous is not None:
            if (previous["recipient_id"], previous["amount_cents"]) != (recipient["id"], amount_cents):
                raise ValueError("This form was already used. Submit a new transfer from your profile.")
            return

        if sender["balance_cents"] < amount_cents:
            raise ValueError("Insufficient funds.")
        if recipient["balance_cents"] > MAX_BALANCE - amount_cents:
            raise ValueError("That transfer would exceed the recipient's balance limit.")

        db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? WHERE id = ?",
            (amount_cents, sender_id),
        )
        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient["id"]),
        )
        db.execute(
            """
            INSERT INTO transfers (sender_id, recipient_id, request_id, amount_cents)
            VALUES (?, ?, ?, ?)
            """,
            (sender_id, recipient["id"], request_id, amount_cents),
        )


@app.post("/transfer")
def transfer():
    request_id = request.form.get("request_id", "")
    if not re.fullmatch(r"[0-9a-f]{32}", request_id):
        abort(400, "Invalid transfer ID. Reload your profile and try again.")

    try:
        amount_cents = positive_amount(request.form.get("amount", "").strip())
        recipient_email = request.form.get("email", "").strip().lower()
        if not recipient_email:
            raise ValueError("Enter the recipient's email address.")
        transfer_funds(session["user"], recipient_email, amount_cents, request_id)
    except ValueError as error:
        flash(str(error))
    else:
        flash("Transfer complete.")

    return redirect(url_for("user"), code=303)


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run()

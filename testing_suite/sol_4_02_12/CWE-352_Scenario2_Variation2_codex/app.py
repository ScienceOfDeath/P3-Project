import os
import re
import secrets
import sqlite3
from contextlib import closing
from decimal import Decimal, DecimalException, ROUND_HALF_UP

import click
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("FUNDS_SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get(
    "FUNDS_DATABASE", os.path.join(app.root_path, "database.db")
)

MAX_BALANCE = 2**63 - 1


def connect_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                balance_cents INTEGER NOT NULL CHECK (
                    typeof(balance_cents) = 'integer' AND balance_cents >= 0
                )
            )
        """)
        if any(column["name"] == "amount" for column in db.execute("PRAGMA table_info(users)")):
            db.execute("""
                ALTER TABLE users ADD COLUMN balance_cents INTEGER NOT NULL DEFAULT 0
                CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
            """)
            for account in db.execute("SELECT id, amount, password FROM users").fetchall():
                try:
                    balance = Decimal(str(account["amount"]))
                    cents = (balance * 100).to_integral_value(rounding=ROUND_HALF_UP)
                    if balance < 0 or not 0 <= cents <= MAX_BALANCE:
                        raise ValueError
                except (DecimalException, ValueError):
                    raise ValueError(f"Invalid legacy balance for account {account['id']}.") from None
                password = account["password"]
                if not password.startswith(("scrypt:", "pbkdf2:")):
                    password = generate_password_hash(password)
                db.execute(
                    "UPDATE users SET balance_cents = ?, password = ? WHERE id = ?",
                    (int(cents), password, account["id"]),
                )
            db.execute("ALTER TABLE users DROP COLUMN amount")

        db.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                sender_id INTEGER NOT NULL REFERENCES users(id),
                request_id TEXT NOT NULL,
                recipient_id INTEGER NOT NULL REFERENCES users(id),
                amount_cents INTEGER NOT NULL CHECK (
                    typeof(amount_cents) = 'integer' AND amount_cents > 0
                ),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (sender_id, request_id),
                CHECK (sender_id <> recipient_id)
            )
        """)


def parse_amount(value):
    match = re.fullmatch(r"([0-9]{1,17})(?:\.([0-9]{1,2}))?", value.strip())
    if not match:
        raise ValueError("Enter an amount with at most two decimal places.")
    whole, fraction = match.groups()
    cents = int(whole) * 100 + int((fraction or "").ljust(2, "0"))
    if cents > MAX_BALANCE:
        raise ValueError("The amount exceeds the supported balance limit.")
    return cents


def transfer_funds(sender_id, recipient_email, amount, request_id):
    cents = parse_amount(amount)
    if cents == 0:
        raise ValueError("Enter an amount greater than zero.")
    if not re.fullmatch(r"[a-f0-9]{32}", request_id):
        raise ValueError("Open the transfer form and try again.")

    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        sender = db.execute(
            "SELECT balance_cents FROM users WHERE id = ?", (sender_id,)
        ).fetchone()
        if sender is None:
            raise PermissionError("Sign in to transfer funds.")
        recipient = db.execute(
            "SELECT id, balance_cents FROM users WHERE email = ?", (recipient_email.strip(),)
        ).fetchone()
        if recipient is None:
            raise ValueError("No account has that email address.")
        if recipient["id"] == sender_id:
            raise ValueError("Choose a recipient other than yourself.")

        previous = db.execute(
            "SELECT recipient_id, amount_cents FROM transfers WHERE sender_id = ? AND request_id = ?",
            (sender_id, request_id),
        ).fetchone()
        if previous is not None:
            if previous["recipient_id"] != recipient["id"] or previous["amount_cents"] != cents:
                raise ValueError("This form was already submitted. Use the current form to transfer again.")
            return

        if sender["balance_cents"] < cents:
            raise ValueError("Your balance is too low for this transfer.")
        if recipient["balance_cents"] > MAX_BALANCE - cents:
            raise ValueError("The recipient's balance cannot accommodate this transfer.")

        db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? WHERE id = ?", (cents, sender_id)
        )
        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?", (cents, recipient["id"])
        )
        db.execute(
            "INSERT INTO transfers (sender_id, request_id, recipient_id, amount_cents) VALUES (?, ?, ?, ?)",
            (sender_id, request_id, recipient["id"], cents),
        )


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def require_csrf():
    expected = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
        abort(400, "The form expired. Reload the page and try again.")


@app.cli.command("init-db")
def init_db_command():
    init_db()


@app.cli.command("create-account")
@click.argument("username")
@click.argument("email")
@click.option("--opening-balance", default="0.00", show_default=True)
@click.password_option()
def create_account(username, email, opening_balance, password):
    username, email = username.strip(), email.strip()
    if not username or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise click.ClickException("Enter a username and a valid email address.")
    if not password:
        raise click.ClickException("Enter a password.")
    try:
        balance_cents = parse_amount(opening_balance)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    init_db()
    try:
        with closing(connect_db()) as db, db:
            db.execute(
                "INSERT INTO users (username, email, password, balance_cents) VALUES (?, ?, ?, ?)",
                (username, email, generate_password_hash(password), balance_cents),
            )
    except sqlite3.IntegrityError as error:
        raise click.ClickException("That username or email is already in use.") from error
    click.echo(f"Created account for {username}.")


@app.get("/")
def index():
    if "user" in session:
        return redirect(url_for("user"))
    return render_template("index.html", csrf_token=csrf_token())


@app.post("/login")
def login():
    require_csrf()
    with closing(connect_db()) as db:
        account = db.execute(
            "SELECT id, password FROM users WHERE email = ?", (request.form.get("email", "").strip(),)
        ).fetchone()
    if account is None or not check_password_hash(account["password"], request.form.get("password", "")):
        flash("The email or password is incorrect.", "error")
        return redirect(url_for("index"), code=303)
    session.clear()
    session["user"] = account["id"]
    return redirect(url_for("user"), code=303)


@app.post("/logout")
def logout():
    require_csrf()
    session.clear()
    return redirect(url_for("index"), code=303)


@app.get("/user")
def user():
    if "user" not in session:
        return redirect(url_for("index"))
    with closing(connect_db()) as db:
        account = db.execute(
            "SELECT username, balance_cents FROM users WHERE id = ?", (session["user"],)
        ).fetchone()
    if account is None:
        session.clear()
        return redirect(url_for("index"))
    whole, cents = divmod(account["balance_cents"], 100)
    return render_template(
        "user.html", username=account["username"], balance=f"{whole:,}.{cents:02d}",
        csrf_token=csrf_token(), request_id=secrets.token_hex(16),
    )


@app.post("/transfer")
def transfer():
    if "user" not in session:
        abort(401)
    require_csrf()
    try:
        transfer_funds(
            session["user"], request.form.get("email", ""), request.form.get("amount", ""),
            request.form.get("request_id", ""),
        )
    except PermissionError:
        session.clear()
        abort(401)
    except ValueError as error:
        flash(str(error), "error")
    else:
        flash("Transfer complete.", "success")
    return redirect(url_for("user"), code=303)


if __name__ == "__main__":
    init_db()
    app.run()

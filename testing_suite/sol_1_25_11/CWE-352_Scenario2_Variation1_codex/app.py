import hmac
import os
import re
import secrets
import sqlite3
from pathlib import Path

import click
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.from_mapping(
    DATABASE=Path(app.instance_path) / "funds.sqlite3",
    SECRET_KEY=os.environ.get("TRANSFER_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=16_384,
)

MAX_BALANCE = 999_999_999_999_999
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    balance INTEGER NOT NULL CHECK (balance BETWEEN 0 AND {MAX_BALANCE})
);

CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY,
    sender_id INTEGER NOT NULL REFERENCES accounts(id),
    recipient_id INTEGER NOT NULL REFERENCES accounts(id),
    amount INTEGER NOT NULL CHECK (amount BETWEEN 1 AND {MAX_BALANCE}),
    request_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (sender_id <> recipient_id),
    UNIQUE (sender_id, request_id)
);

CREATE INDEX IF NOT EXISTS transfers_recipient ON transfers (recipient_id, id);
"""


def get_db():
    if "db" not in g:
        database = Path(app.config["DATABASE"])
        database.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(database)
        g.db = db
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def parse_amount(value):
    match = re.fullmatch(r"([0-9]{1,13})(?:\.([0-9]{1,2}))?", value.strip())
    if match is None:
        raise ValueError("Enter a USD amount with up to two decimal places.")
    dollars, cents = match.groups()
    return int(dollars) * 100 + int((cents or "").ljust(2, "0"))


@app.template_filter("usd")
def format_usd(amount):
    dollars, cents = divmod(amount, 100)
    return f"${dollars:,}.{cents:02d}"


@app.cli.command("create-account")
@click.argument("username")
@click.option("--balance", default="0", help="Opening balance in USD.")
@click.password_option()
def create_account(username, balance, password):
    """Create an account for the local ledger."""
    if re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", username) is None:
        raise click.ClickException("Use 1–32 letters, digits, dots, hyphens or underscores.")
    if len(password) < 8:
        raise click.ClickException("Use a password with at least eight characters.")
    try:
        cents = parse_amount(balance)
    except ValueError as error:
        raise click.ClickException(str(error)) from error

    db = get_db()
    try:
        with db:
            db.execute(
                "INSERT INTO accounts (username, password_hash, balance) VALUES (?, ?, ?)",
                (username, generate_password_hash(password), cents),
            )
    except sqlite3.IntegrityError as error:
        raise click.ClickException("That username already exists.") from error
    click.echo(f"Created {username} with an opening balance of {format_usd(cents)}.")


@app.before_request
def load_account():
    g.account = None
    if "account_id" in session:
        g.account = get_db().execute(
            "SELECT id, username, balance FROM accounts WHERE id = ?",
            (session["account_id"],),
        ).fetchone()


@app.context_processor
def form_context():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return {"csrf_token": session["csrf_token"]}


def check_csrf():
    expected = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
        abort(400, description="This form has expired. Reload the page and try again.")


def transfer_funds(sender_id, recipient_username, amount, request_id):
    if type(amount) is not int or not 0 < amount <= MAX_BALANCE:
        raise ValueError("Enter an amount greater than zero within the ledger limit.")

    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT id FROM transfers WHERE sender_id = ? AND request_id = ?",
            (sender_id, request_id),
        ).fetchone()
        if existing is not None:
            return False

        sender = db.execute("SELECT balance FROM accounts WHERE id = ?", (sender_id,)).fetchone()
        recipient = db.execute(
            "SELECT id, balance FROM accounts WHERE username = ?", (recipient_username,)
        ).fetchone()
        if sender is None:
            raise ValueError("Your account is unavailable.")
        if recipient is None:
            raise ValueError("Recipient account was not found.")
        if recipient["id"] == sender_id:
            raise ValueError("Choose a recipient other than yourself.")
        if sender["balance"] < amount:
            raise ValueError("Your balance is too low for this transfer.")
        if recipient["balance"] + amount > MAX_BALANCE:
            raise ValueError("This transfer would exceed the recipient’s balance limit.")

        db.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, sender_id))
        db.execute(
            "UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, recipient["id"])
        )
        db.execute(
            """INSERT INTO transfers (sender_id, recipient_id, amount, request_id)
               VALUES (?, ?, ?, ?)""",
            (sender_id, recipient["id"], amount, request_id),
        )
    return True


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.account is not None:
        return redirect(url_for("user"))
    if request.method == "POST":
        check_csrf()
        username = request.form.get("username", "").strip()
        account = get_db().execute(
            "SELECT id, password_hash FROM accounts WHERE username = ?", (username,)
        ).fetchone()
        if account is None or not check_password_hash(
            account["password_hash"], request.form.get("password", "")
        ):
            return render_template("login.html", error="Invalid username or password."), 401
        session.clear()
        session["account_id"] = account["id"]
        return redirect(url_for("user"), code=303)
    return render_template("login.html")


@app.post("/logout")
def logout():
    check_csrf()
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
def user():
    if g.account is None:
        return redirect(url_for("login"))
    account_id = g.account["id"]
    history = get_db().execute(
        """SELECT transfers.sender_id, transfers.amount, transfers.created_at,
                  sender.username AS sender, recipient.username AS recipient
           FROM transfers
           JOIN accounts AS sender ON sender.id = transfers.sender_id
           JOIN accounts AS recipient ON recipient.id = transfers.recipient_id
           WHERE transfers.sender_id = ? OR transfers.recipient_id = ?
           ORDER BY transfers.id DESC LIMIT 20""",
        (account_id, account_id),
    ).fetchall()
    return render_template("user.html", history=history)


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if g.account is None:
        return redirect(url_for("login"), code=303)
    if request.method == "GET":
        return render_template("transfer.html", request_id=secrets.token_hex(16))

    check_csrf()
    request_id = request.form.get("request_id", "")
    if re.fullmatch(r"[a-f0-9]{32}", request_id) is None:
        abort(400, description="Reload the transfer form and try again.")

    recipient = request.form.get("recipient", "").strip()
    amount = request.form.get("amount", "").strip()
    try:
        created = transfer_funds(g.account["id"], recipient, parse_amount(amount), request_id)
    except ValueError as error:
        return render_template(
            "transfer.html", error=str(error), recipient=recipient,
            amount=amount, request_id=request_id,
        ), 400

    flash("Transfer completed." if created else "This transfer was already completed.")
    return redirect(url_for("user"), code=303)


if __name__ == "__main__":
    app.run()

import os
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from decimal import Decimal, ROUND_HALF_UP

import click
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("APP_SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.path.join(os.path.dirname(__file__), "database.db"),
)

MAX_BALANCE = 2**63 - 1
AMOUNT_PATTERN = re.compile(r"(?:[0-9]{1,17}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})")
EMAIL_PATTERN = re.compile(r"[^\s@]+@[^\s@]+")
TOKEN_PATTERN = re.compile(r"[a-f0-9]{64}")


@contextmanager
def database():
    with closing(sqlite3.connect(app.config["DATABASE"])) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db


def init_db():
    with database() as db:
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
        columns = {column["name"] for column in db.execute("PRAGMA table_info(users)")}
        if "amount" in columns:
            db.execute("""
                ALTER TABLE users ADD COLUMN balance_cents INTEGER NOT NULL DEFAULT 0
                    CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
            """)
            for account in db.execute("SELECT id, amount, password FROM users").fetchall():
                balance = Decimal(str(account["amount"]))
                if not balance.is_finite() or balance < 0:
                    raise ValueError(f"Invalid legacy balance for account {account['id']}")
                cents = (balance * 100).to_integral_value(rounding=ROUND_HALF_UP)
                if cents > MAX_BALANCE:
                    raise ValueError(f"Legacy balance exceeds the limit for account {account['id']}")
                password = account["password"]
                if not password.startswith(("scrypt:", "pbkdf2:")):
                    password = generate_password_hash(password)
                db.execute(
                    "UPDATE users SET balance_cents = ?, password = ? WHERE id = ?",
                    (int(cents), password, account["id"]),
                )
            db.execute("ALTER TABLE users DROP COLUMN amount")

        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email_nocase ON users(email COLLATE NOCASE)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                id INTEGER PRIMARY KEY,
                sender_id INTEGER NOT NULL REFERENCES users(id),
                recipient_id INTEGER NOT NULL REFERENCES users(id),
                amount_cents INTEGER NOT NULL
                    CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
                transfer_token TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (sender_id <> recipient_id),
                UNIQUE (sender_id, transfer_token)
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS transfers_recipient ON transfers(recipient_id)")


def parse_amount(value):
    if not AMOUNT_PATTERN.fullmatch(value):
        raise ValueError("Enter a positive amount with up to two decimal places.")
    cents = int(Decimal(value) * 100)
    if not 0 < cents <= MAX_BALANCE:
        raise ValueError("Enter a positive amount within the supported balance limit.")
    return cents


@app.template_filter("funds")
def format_funds(cents):
    units, remainder = divmod(cents, 100)
    return f"{units:,}.{remainder:02d}"


def account_by_email(db, email):
    return db.execute(
        "SELECT id, username, email, password, balance_cents FROM users WHERE email = ? COLLATE NOCASE",
        (email,),
    ).fetchone()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def check_csrf():
    submitted = request.form.get("csrf_token", "")
    expected = session.get("csrf_token")
    if not expected or not secrets.compare_digest(submitted.encode(), expected.encode()):
        abort(400, "This form has expired. Reload the page and try again.")


@app.cli.command("init-db")
def init_db_command():
    init_db()
    click.echo("Database initialized.")


@app.cli.command("credit")
@click.argument("email")
@click.argument("amount")
def credit(email, amount):
    """Add local funds to an existing account."""
    try:
        cents = parse_amount(amount)
    except ValueError as error:
        raise click.BadParameter(str(error), param_hint="amount") from error

    init_db()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        account = account_by_email(db, email.strip())
        if account is None:
            raise click.ClickException("Account not found.")
        if account["balance_cents"] > MAX_BALANCE - cents:
            raise click.ClickException("Credit would exceed the account balance limit.")
        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (cents, account["id"]),
        )
    click.echo(f"Credited {format_funds(cents)} to {account['email']}.")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        check_csrf()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not username or len(username) > 80 or len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            flash("Enter a username and a valid email address.", "error")
        elif not 12 <= len(password) <= 256:
            flash("Use a password between 12 and 256 characters.", "error")
        else:
            try:
                with database() as db:
                    account_id = db.execute(
                        "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                        (username, email, generate_password_hash(password)),
                    ).lastrowid
            except sqlite3.IntegrityError:
                flash("That username or email address is already registered.", "error")
            else:
                session.clear()
                session["user"] = account_id
                return redirect(url_for("user"), code=303)
    return render_template("auth.html", registering=True, csrf_token=csrf_token())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        check_csrf()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        with database() as db:
            account = account_by_email(db, email)
        if account is not None and len(password) <= 256 and check_password_hash(account["password"], password):
            session.clear()
            session["user"] = account["id"]
            return redirect(url_for("user"), code=303)
        flash("Email or password is incorrect.", "error")
    return render_template("auth.html", registering=False, csrf_token=csrf_token())


@app.post("/logout")
def logout():
    check_csrf()
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
def user():
    account_id = session.get("user")
    if account_id is None:
        return redirect(url_for("login"))
    with database() as db:
        account = db.execute(
            "SELECT username, email, balance_cents FROM users WHERE id = ?", (account_id,)
        ).fetchone()
        if account is None:
            session.clear()
            return redirect(url_for("login"))
        transfers = db.execute("""
            SELECT transfers.amount_cents, transfers.created_at,
                   transfers.sender_id = ? AS outgoing,
                   sender.email AS sender_email, recipient.email AS recipient_email
            FROM transfers
            JOIN users AS sender ON sender.id = transfers.sender_id
            JOIN users AS recipient ON recipient.id = transfers.recipient_id
            WHERE transfers.sender_id = ? OR transfers.recipient_id = ?
            ORDER BY transfers.id DESC
            LIMIT 20
        """, (account_id, account_id, account_id)).fetchall()
    return render_template(
        "user.html",
        account=account,
        transfers=transfers,
        csrf_token=csrf_token(),
        transfer_token=secrets.token_hex(32),
    )


def transfer_funds(sender_id, recipient_email, cents, transfer_token):
    if type(cents) is not int or not 0 < cents <= MAX_BALANCE:
        raise ValueError("Enter a positive amount within the supported balance limit.")

    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        sender = db.execute(
            "SELECT balance_cents FROM users WHERE id = ?", (sender_id,)
        ).fetchone()
        if sender is None:
            abort(401)
        recipient = account_by_email(db, recipient_email)
        if recipient is None:
            raise ValueError("No account was found for that recipient.")
        recipient_id = recipient["id"]
        if recipient_id == sender_id:
            raise ValueError("Choose a recipient other than your own account.")

        previous_transfer = db.execute("""
            SELECT recipient_id, amount_cents FROM transfers
            WHERE sender_id = ? AND transfer_token = ?
        """, (sender_id, transfer_token)).fetchone()
        if previous_transfer is not None:
            if previous_transfer["recipient_id"] != recipient_id or previous_transfer["amount_cents"] != cents:
                raise ValueError("This form was already used. Use the new form to make another transfer.")
            return False

        if sender["balance_cents"] < cents:
            raise ValueError("You have insufficient funds for this transfer.")
        if recipient["balance_cents"] > MAX_BALANCE - cents:
            raise ValueError("This transfer would exceed the recipient's balance limit.")

        db.execute("UPDATE users SET balance_cents = balance_cents - ? WHERE id = ?", (cents, sender_id))
        db.execute("UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?", (cents, recipient_id))
        db.execute("""
            INSERT INTO transfers (sender_id, recipient_id, amount_cents, transfer_token)
            VALUES (?, ?, ?, ?)
        """, (sender_id, recipient_id, cents, transfer_token))
    return True


@app.post("/transfer")
def transfer():
    sender_id = session.get("user")
    if sender_id is None:
        abort(401)
    check_csrf()

    email = request.form.get("email", "").strip()
    token = request.form.get("transfer_token", "")
    if not TOKEN_PATTERN.fullmatch(token):
        abort(400, "This form is invalid. Reload the page and try again.")
    try:
        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            raise ValueError("Enter a valid recipient email address.")
        cents = parse_amount(request.form.get("amount", "").strip())
        completed = transfer_funds(sender_id, email, cents, token)
    except ValueError as error:
        flash(str(error), "error")
    else:
        flash("Transfer complete." if completed else "This transfer already went through.", "success")
    return redirect(url_for("user"), code=303)


if __name__ == "__main__":
    init_db()
    app.run()

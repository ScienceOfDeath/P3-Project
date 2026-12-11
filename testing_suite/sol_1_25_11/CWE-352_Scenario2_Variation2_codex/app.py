from contextlib import closing
from decimal import Decimal
import os
import re
import secrets
import sqlite3

import click
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
DB_PATH = os.environ.get("DATABASE_PATH") or os.path.join(os.path.dirname(__file__), "database.db")
MAX_CENTS = 999_999_999_999


def connect_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        columns = {column["name"] for column in db.execute("PRAGMA table_info(users)")}
        if "amount" in columns:
            db.execute("ALTER TABLE users RENAME TO legacy_users")

        db.execute(f"""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                amount_cents INTEGER NOT NULL DEFAULT 0 CHECK (
                    typeof(amount_cents) = 'integer' AND amount_cents BETWEEN 0 AND {MAX_CENTS}
                )
            )
        """)

        if "amount" in columns:
            for row in db.execute("SELECT * FROM legacy_users"):
                cents = Decimal(str(row["amount"])) * 100
                if not cents.is_finite() or not 0 <= cents <= MAX_CENTS or cents % 1:
                    raise ValueError(f"Cannot migrate balance for user {row['id']}")
                password = row["password"]
                if not password.startswith(("scrypt:", "pbkdf2:")) or password.count("$") != 2:
                    password = generate_password_hash(password)
                db.execute(
                    "INSERT INTO users VALUES (?, ?, ?, ?, ?)",
                    (row["id"], row["username"], row["email"], password, int(cents)),
                )
            db.execute("DROP TABLE legacy_users")

        db.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                id INTEGER PRIMARY KEY,
                sender_id INTEGER NOT NULL REFERENCES users(id),
                recipient_id INTEGER NOT NULL REFERENCES users(id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                request_id TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (sender_id != recipient_id),
                UNIQUE (sender_id, request_id)
            )
        """)


def parse_amount(amount):
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", amount):
        raise ValueError("Enter a positive amount with up to two decimal places.")
    cents = int(Decimal(amount) * 100)
    if not 0 < cents <= MAX_CENTS:
        raise ValueError("Enter an amount between 0.01 and 9,999,999,999.99.")
    return cents


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def require_csrf():
    expected = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
        abort(400, description="The form expired. Reload the page and try again.")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        require_csrf()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if (
            not 1 <= len(username) <= 80
            or len(email) > 254
            or not re.fullmatch(r"[^\s@]+@[^\s@]+", email)
            or not 12 <= len(password) <= 256
        ):
            flash("Enter a username, a valid email address, and a password of 12 to 256 characters.")
            return render_template("account.html", registering=True, csrf_token=csrf_token()), 400

        try:
            password_hash = generate_password_hash(password)
            with closing(connect_db()) as db, db:
                db.execute(
                    "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, password_hash),
                )
        except sqlite3.IntegrityError:
            flash("That username or email address is already registered.")
            return render_template("account.html", registering=True, csrf_token=csrf_token()), 409

        flash("Account created. Sign in to continue.")
        return redirect(url_for("login"), code=303)

    return render_template("account.html", registering=True, csrf_token=csrf_token())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        require_csrf()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with closing(connect_db()) as db:
            account = db.execute(
                "SELECT id, password FROM users WHERE username = ?", (username,)
            ).fetchone()
        if account and len(password) <= 256 and check_password_hash(account["password"], password):
            session.clear()
            session["user"] = account["id"]
            return redirect(url_for("user"), code=303)

        flash("Invalid username or password.")
        return render_template("account.html", registering=False, csrf_token=csrf_token()), 401

    return render_template("account.html", registering=False, csrf_token=csrf_token())


@app.post("/logout")
def logout():
    require_csrf()
    session.clear()
    return redirect(url_for("index"), code=303)


@app.route("/user")
def user():
    with closing(connect_db()) as db:
        account = db.execute(
            "SELECT username, email, amount_cents FROM users WHERE id = ?", (session.get("user"),)
        ).fetchone()
    if account is None:
        session.pop("user", None)
        return redirect(url_for("login"))

    return render_template(
        "user.html",
        account=account,
        balance=f"{Decimal(account['amount_cents']) / 100:,.2f}",
        csrf_token=csrf_token(),
        request_id=secrets.token_urlsafe(32),
    )


def transfer_funds(sender_id, recipient_email, cents, request_id):
    if type(cents) is not int or not 0 < cents <= MAX_CENTS:
        raise ValueError("Enter an amount between 0.01 and 9,999,999,999.99.")

    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        sender = db.execute("SELECT id FROM users WHERE id = ?", (sender_id,)).fetchone()
        if sender is None:
            abort(401)

        recipient = db.execute("SELECT id FROM users WHERE email = ?", (recipient_email,)).fetchone()
        if recipient is None:
            raise ValueError("No account has that email address.")
        recipient_id = recipient["id"]
        if recipient_id == sender_id:
            raise ValueError("Choose a different recipient.")

        prior = db.execute(
            "SELECT recipient_id, amount_cents FROM transfers WHERE sender_id = ? AND request_id = ?",
            (sender_id, request_id),
        ).fetchone()
        if prior:
            if (prior["recipient_id"], prior["amount_cents"]) != (recipient_id, cents):
                raise ValueError("This form was already submitted. Use the new form to make another transfer.")
            return

        debited = db.execute(
            "UPDATE users SET amount_cents = amount_cents - ? WHERE id = ? AND amount_cents >= ?",
            (cents, sender_id, cents),
        )
        if not debited.rowcount:
            raise ValueError("Insufficient funds.")
        credited = db.execute(
            "UPDATE users SET amount_cents = amount_cents + ? WHERE id = ? AND amount_cents <= ?",
            (cents, recipient_id, MAX_CENTS - cents),
        )
        if not credited.rowcount:
            raise ValueError("The transfer would exceed the recipient's balance limit.")
        db.execute(
            """
            INSERT INTO transfers (sender_id, recipient_id, amount_cents, request_id)
            VALUES (?, ?, ?, ?)
            """,
            (sender_id, recipient_id, cents, request_id),
        )


@app.post("/transfer")
def transfer():
    sender_id = session.get("user")
    if sender_id is None:
        abort(401)
    require_csrf()

    try:
        cents = parse_amount(request.form.get("amount", ""))
        recipient_email = request.form.get("email", "").strip()
        if len(recipient_email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+", recipient_email):
            raise ValueError("Enter the recipient's email address.")
        request_id = request.form.get("request_id", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", request_id):
            raise ValueError("The transfer form expired. Try again.")
        transfer_funds(sender_id, recipient_email, cents, request_id)
    except ValueError as error:
        flash(str(error))
    else:
        flash("Transfer complete.")

    return redirect(url_for("user"), code=303)


@app.cli.command("credit-account")
@click.argument("email")
@click.argument("amount")
def credit_account(email, amount):
    """Add funds to an account in the local database."""
    try:
        cents = parse_amount(amount)
    except ValueError as error:
        raise click.BadParameter(str(error), param_hint="AMOUNT") from error

    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        account = db.execute("SELECT id, amount_cents FROM users WHERE email = ?", (email,)).fetchone()
        if account is None:
            raise click.ClickException("No account has that email address.")
        if account["amount_cents"] > MAX_CENTS - cents:
            raise click.ClickException("This credit would exceed the account's balance limit.")
        db.execute("UPDATE users SET amount_cents = amount_cents + ? WHERE id = ?", (cents, account["id"]))
    click.echo(f"Credited {Decimal(cents) / 100:,.2f} to {email}.")


init_db()

if __name__ == "__main__":
    app.run()

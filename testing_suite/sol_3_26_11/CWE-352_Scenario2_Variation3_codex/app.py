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
MAX_BALANCE_CENTS = (1 << 63) - 1

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db(db):
    if db.execute("PRAGMA user_version").fetchone()[0] >= 1:
        return

    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] >= 1:
            return

        legacy_users = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()
        if legacy_users:
            db.execute("ALTER TABLE users RENAME TO legacy_users")

        db.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                balance_cents INTEGER NOT NULL DEFAULT 0
                    CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
            )
        """)
        if legacy_users:
            rows = db.execute(
                "SELECT id, username, email, password, balance FROM legacy_users"
            )
            for user_id, username, email, password, balance in rows:
                cents = (Decimal(str(balance)) * 100).to_integral_value(rounding=ROUND_HALF_UP)
                db.execute(
                    "INSERT INTO users (id, username, email, password, balance_cents) VALUES (?, ?, ?, ?, ?)",
                    (user_id, username, email, password, int(cents)),
                )
            db.execute("DROP TABLE legacy_users")

        db.execute("""
            CREATE TABLE transfers (
                sender_id INTEGER NOT NULL REFERENCES users(id),
                recipient_id INTEGER NOT NULL REFERENCES users(id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                submission_id TEXT NOT NULL,
                PRIMARY KEY (sender_id, submission_id),
                CHECK (sender_id <> recipient_id)
            )
        """)
        db.execute("PRAGMA user_version = 1")

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        init_db(g.db)
    return g.db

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
                db.execute("INSERT INTO users (username, email, password) VALUES (?,?,?)", (username, email, generate_password_hash(password)))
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
        "SELECT balance_cents FROM users WHERE id=?", (session["user_id"],)
    ).fetchone()
    if row is None:
        session.clear()
        return redirect(url_for("login"))

    if "transfer_csrf_token" not in session:
        session["transfer_csrf_token"] = secrets.token_hex(32)
    whole, cents = divmod(row["balance_cents"], 100)
    return render_template(
        "user.html",
        balance=f"{whole}.{cents:02d}",
        csrf_token=session["transfer_csrf_token"],
        submission_id=secrets.token_hex(16),
    )


def parse_amount(value):
    value = value.strip()
    if len(value) > 20 or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]{0,2})?|\.[0-9]{1,2})", value):
        raise ValueError("Enter a positive amount with up to two decimal places.")
    cents = int(Decimal(value) * 100)
    if not 0 < cents <= MAX_BALANCE_CENTS:
        raise ValueError("Enter a positive amount within the supported balance range.")
    return cents


def transfer_funds(db, sender_id, recipient_email, amount_cents, submission_id):
    with db:
        db.execute("BEGIN IMMEDIATE")
        recipient = db.execute(
            "SELECT id, balance_cents FROM users WHERE email=?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise ValueError("No account found for that recipient email.")
        if recipient["id"] == sender_id:
            raise ValueError("Choose a recipient other than yourself.")

        previous = db.execute(
            "SELECT recipient_id, amount_cents FROM transfers WHERE sender_id=? AND submission_id=?",
            (sender_id, submission_id),
        ).fetchone()
        if previous is not None:
            if previous["recipient_id"] != recipient["id"] or previous["amount_cents"] != amount_cents:
                raise ValueError("This form was already used. Submit a new transfer from your account page.")
            return

        debit = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? WHERE id=? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        )
        if debit.rowcount != 1:
            raise ValueError("Insufficient funds.")
        if recipient["balance_cents"] > MAX_BALANCE_CENTS - amount_cents:
            raise ValueError("This transfer would exceed the recipient's balance limit.")

        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id=?",
            (amount_cents, recipient["id"]),
        )
        db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents, submission_id) VALUES (?, ?, ?, ?)",
            (sender_id, recipient["id"], amount_cents, submission_id),
        )


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    expected_token = session.get("transfer_csrf_token")
    submitted_token = request.form.get("csrf_token", "")
    submission_id = request.form.get("submission_id", "")
    if (
        not expected_token
        or not secrets.compare_digest(expected_token.encode(), submitted_token.encode())
        or not re.fullmatch(r"[0-9a-f]{32}", submission_id)
    ):
        flash("Open your account page and submit the transfer again.")
        return redirect(url_for("user"))

    try:
        amount_cents = parse_amount(request.form.get("amount", ""))
        recipient_email = request.form.get("email", "").strip()
        transfer_funds(get_db(), session["user_id"], recipient_email, amount_cents, submission_id)
    except ValueError as error:
        flash(str(error))
    except sqlite3.Error:
        app.logger.exception("Transfer failed")
        flash("The transfer could not be completed. Please try again.")
    else:
        flash("Transfer complete.")
    return redirect(url_for("user"))


@app.cli.command("credit-account")
@click.argument("email")
@click.argument("amount")
def credit_account(email, amount):
    """Add funds to an account by email."""
    try:
        amount_cents = parse_amount(amount)
    except ValueError as error:
        raise click.BadParameter(str(error), param_hint="amount") from error

    db = get_db()
    with db:
        credit = db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE email=? AND balance_cents <= ?",
            (amount_cents, email, MAX_BALANCE_CENTS - amount_cents),
        )
        if credit.rowcount != 1:
            raise click.ClickException("Account not found or credit would exceed its balance limit.")
    click.echo("Account credited.")


if __name__ == "__main__":
    app.run()

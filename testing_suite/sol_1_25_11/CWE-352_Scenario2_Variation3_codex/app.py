from flask import Flask, request, session, render_template, g, redirect, url_for, flash
from decimal import Decimal, ROUND_HALF_UP
import os
import re
import sqlite3
from functools import wraps
import click
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MAX_CENTS = 2**63 - 1


def parse_amount(value):
    if not re.fullmatch(r"(?:[0-9]{1,17}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", value):
        return None
    cents = int(Decimal(value) * 100)
    return cents if 0 < cents <= MAX_CENTS else None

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
        if any(column["name"] == "balance" for column in db.execute("PRAGMA table_info(users)")):
            db.execute("""
                ALTER TABLE users ADD COLUMN balance_cents INTEGER NOT NULL DEFAULT 0
                    CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
            """)
            for account in db.execute("SELECT id, balance FROM users").fetchall():
                cents = (Decimal(str(account["balance"])) * 100).to_integral_value(
                    rounding=ROUND_HALF_UP
                )
                db.execute(
                    "UPDATE users SET balance_cents = ? WHERE id = ?",
                    (int(cents), account["id"]),
                )
            db.execute("ALTER TABLE users DROP COLUMN balance")

        db.execute("""
            CREATE TABLE transfers (
                sender_id INTEGER NOT NULL REFERENCES users(id),
                recipient_id INTEGER NOT NULL REFERENCES users(id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                request_id TEXT NOT NULL,
                PRIMARY KEY (sender_id, request_id),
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
        "SELECT balance_cents FROM users WHERE id = ?", (session["user_id"],)
    ).fetchone()
    if row is None:
        session.clear()
        return redirect(url_for("login"))
    if "transfer_csrf_token" not in session:
        session["transfer_csrf_token"] = secrets.token_hex(32)
    whole, cents = divmod(row["balance_cents"], 100)
    return render_template(
        "user.html", balance=f"{whole}.{cents:02d}", request_id=secrets.token_hex(16)
    )


class TransferError(Exception):
    pass


def transfer_funds(db, sender_id, recipient_email, cents, request_id):
    with db:
        db.execute("BEGIN IMMEDIATE")
        recipient = db.execute(
            "SELECT id, balance_cents FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise TransferError("No account matches that recipient email.")
        recipient_id = recipient["id"]
        if recipient_id == sender_id:
            raise TransferError("Choose a recipient other than yourself.")

        previous = db.execute(
            "SELECT recipient_id, amount_cents FROM transfers WHERE sender_id = ? AND request_id = ?",
            (sender_id, request_id),
        ).fetchone()
        if previous is not None:
            if (previous["recipient_id"], previous["amount_cents"]) != (recipient_id, cents):
                raise TransferError("This form was already submitted. Use the new form to send funds.")
            return

        debited = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? WHERE id = ? AND balance_cents >= ?",
            (cents, sender_id, cents),
        )
        if debited.rowcount != 1:
            raise TransferError("Insufficient funds.")
        if recipient["balance_cents"] > MAX_CENTS - cents:
            raise TransferError("The recipient account cannot hold that amount.")
        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (cents, recipient_id),
        )
        db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents, request_id) VALUES (?, ?, ?, ?)",
            (sender_id, recipient_id, cents, request_id),
        )

@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    token = request.form.get("csrf_token", "")
    expected_token = session.get("transfer_csrf_token")
    request_id = request.form.get("request_id", "")
    if (
        not expected_token
        or not secrets.compare_digest(token.encode(), expected_token.encode())
        or not re.fullmatch(r"[0-9a-f]{32}", request_id)
    ):
        flash("The transfer form has expired. Please try again.", "error")
        return redirect(url_for("user"), code=303)

    recipient_email = request.form.get("email", "").strip()
    cents = parse_amount(request.form.get("amount", "").strip())
    if not recipient_email or cents is None:
        flash("Enter a recipient email and a valid positive amount with up to two decimal places.", "error")
        return redirect(url_for("user"), code=303)

    try:
        transfer_funds(get_db(), session["user_id"], recipient_email, cents, request_id)
    except TransferError as error:
        flash(str(error), "error")
    except sqlite3.Error:
        app.logger.exception("Transfer failed")
        flash("The transfer could not be completed. Please try again.", "error")
    else:
        flash("Transfer completed.", "success")
    return redirect(url_for("user"), code=303)


@app.cli.command("credit-account")
@click.argument("email")
@click.argument("amount")
def credit_account(email, amount):
    """Add funds to a local account."""
    cents = parse_amount(amount)
    if cents is None:
        raise click.ClickException("Enter a valid positive amount with up to two decimal places.")
    db = get_db()
    with db:
        credited = db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE email = ? AND balance_cents <= ?",
            (cents, email, MAX_CENTS - cents),
        )
        if credited.rowcount != 1:
            raise click.ClickException("The account does not exist or cannot hold that amount.")
    click.echo("Account credited.")

if __name__ == "__main__":
    app.run()

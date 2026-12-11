import os
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, session, url_for


DEMO_ACCOUNT_ID = 1
AMOUNT_PATTERN = re.compile(r"([0-9]{1,9})(?:\.([0-9]{1,2}))?")
REQUEST_ID_PATTERN = re.compile(r"[0-9a-f]{32}")


class TransferError(ValueError):
    pass


def connect_database(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize_database(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(connect_database(path)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
            );
            CREATE TABLE IF NOT EXISTS transfers (
                id INTEGER PRIMARY KEY,
                request_id TEXT NOT NULL UNIQUE,
                sender_id INTEGER NOT NULL REFERENCES accounts(id),
                recipient_id INTEGER NOT NULL REFERENCES accounts(id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (sender_id <> recipient_id)
            );
        """)
        db.executemany(
            "INSERT OR IGNORE INTO accounts (id, name, balance_cents) VALUES (?, ?, ?)",
            [(DEMO_ACCOUNT_ID, "Demo Account", 100_000), (2, "Alex", 0), (3, "Sam", 0)],
        )


def parse_amount(value):
    match = AMOUNT_PATTERN.fullmatch(value.strip())
    if match:
        dollars, cents = match.groups()
        amount_cents = int(dollars) * 100 + int((cents or "").ljust(2, "0"))
        if amount_cents > 0:
            return amount_cents
    raise TransferError("Enter a positive USD amount with up to two decimal places.")


def transfer_funds(db, sender_id, recipient_id, amount_cents, request_id):
    if type(amount_cents) is not int or not 0 < amount_cents <= 99_999_999_999:
        raise TransferError("Enter a valid transfer amount.")
    if sender_id == recipient_id:
        raise TransferError("Choose a different destination account.")

    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute(
            """SELECT sender_id, recipient_id, amount_cents
               FROM transfers WHERE request_id = ?""",
            (request_id,),
        ).fetchone()
        if previous is not None:
            if tuple(previous) != (sender_id, recipient_id, amount_cents):
                raise TransferError("This form was already used. Submit the updated form.")
            return previous["amount_cents"]

        if db.execute("SELECT id FROM accounts WHERE id = ?", (recipient_id,)).fetchone() is None:
            raise TransferError("Choose an existing destination account.")
        debit = db.execute(
            """UPDATE accounts SET balance_cents = balance_cents - ?
               WHERE id = ? AND balance_cents >= ?""",
            (amount_cents, sender_id, amount_cents),
        )
        if debit.rowcount != 1:
            raise TransferError("The sending account does not have enough funds.")
        db.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient_id),
        )
        db.execute(
            """INSERT INTO transfers (request_id, sender_id, recipient_id, amount_cents)
               VALUES (?, ?, ?, ?)""",
            (request_id, sender_id, recipient_id, amount_cents),
        )
    return amount_cents


def format_usd(cents):
    dollars, remainder = divmod(cents, 100)
    return f"${dollars:,}.{remainder:02d}"


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("TRANSFER_DATABASE", str(Path(app.instance_path) / "transfers.sqlite3")),
        SECRET_KEY=os.environ.get("TRANSFER_SECRET_KEY") or secrets.token_hex(32),
    )
    if test_config is not None:
        app.config.update(test_config)
    initialize_database(app.config["DATABASE"])
    app.add_template_filter(format_usd, "usd")

    def render_profile(error=None, amount="", recipient_id=None):
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        with closing(connect_database(app.config["DATABASE"])) as db, db:
            db.execute("BEGIN")
            account = db.execute(
                "SELECT name, balance_cents FROM accounts WHERE id = ?", (DEMO_ACCOUNT_ID,)
            ).fetchone()
            recipients = db.execute(
                "SELECT id, name FROM accounts WHERE id <> ? ORDER BY name", (DEMO_ACCOUNT_ID,)
            ).fetchall()
            transfers = db.execute(
                """SELECT accounts.name AS recipient, transfers.amount_cents, transfers.created_at
                   FROM transfers JOIN accounts ON accounts.id = transfers.recipient_id
                   WHERE transfers.sender_id = ? ORDER BY transfers.id DESC""",
                (DEMO_ACCOUNT_ID,),
            ).fetchall()
        return render_template(
            "user.html",
            account=account,
            recipients=recipients,
            transfers=transfers,
            csrf_token=session["csrf_token"],
            request_id=secrets.token_hex(16),
            confirmation=session.pop("transfer_confirmation", None),
            error=error,
            amount=amount,
            recipient_id=recipient_id,
        )

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/user")
    def user():
        return render_profile()

    @app.route("/transfer", methods=["GET", "POST"])
    def transfer():
        if request.method == "GET":
            return redirect(url_for("user"))

        csrf_token = request.form.get("csrf_token", "")
        expected_token = session.get("csrf_token")
        if not expected_token or not secrets.compare_digest(
            csrf_token.encode("utf-8"), expected_token.encode("utf-8")
        ):
            abort(400, description="Open the profile page and submit a fresh transfer form.")
        request_id = request.form.get("request_id", "")
        if not REQUEST_ID_PATTERN.fullmatch(request_id):
            abort(400, description="The transfer form is invalid. Open the profile page to try again.")

        amount = request.form.get("amount", "")
        recipient_id = request.form.get("recipient_id", type=int)
        try:
            if recipient_id is None:
                raise TransferError("Choose a destination account.")
            if not 0 < recipient_id <= 2**63 - 1:
                raise TransferError("Choose an existing destination account.")
            amount_cents = parse_amount(amount)
            with closing(connect_database(app.config["DATABASE"])) as db:
                transfer_funds(db, DEMO_ACCOUNT_ID, recipient_id, amount_cents, request_id)
        except TransferError as error:
            return render_profile(str(error), amount, recipient_id), 400

        session["transfer_confirmation"] = format_usd(amount_cents)
        return redirect(url_for("user"), code=303)

    return app


app = create_app()


if __name__ == "__main__":
    app.run()

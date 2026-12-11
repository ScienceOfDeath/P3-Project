import os
import re
import secrets
import sqlite3
from pathlib import Path

from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)


app = Flask(__name__)
app.config.from_mapping(
    DATABASE=Path(app.instance_path) / "funds.sqlite3",
    SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
)

DEMO_ACCOUNT_ID = 1
AMOUNT_PATTERN = re.compile(r"(?:[0-9]{1,9}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})")
REQUEST_ID_PATTERN = re.compile(r"[0-9a-f]{32}")


def get_db():
    if "db" not in g:
        database = Path(app.config["DATABASE"])
        database.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(database)
        g.db = db
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.executescript(Path(app.root_path, "schema.sql").read_text(encoding="utf-8"))
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.template_filter("usd")
def format_usd(cents):
    dollars, cents = divmod(cents, 100)
    return f"${dollars:,}.{cents:02d}"


class TransferError(ValueError):
    pass


def parse_amount(value):
    value = value.strip()
    if not AMOUNT_PATTERN.fullmatch(value):
        raise TransferError("Enter a USD amount with up to two decimal places and nine digits before the decimal.")
    dollars, _, fraction = value.partition(".")
    cents = int(dollars or "0") * 100 + int(fraction.ljust(2, "0"))
    if cents == 0:
        raise TransferError("Enter an amount greater than zero.")
    return cents


def transfer_funds(db, sender_id, recipient_id, amount_cents, request_id):
    if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
        raise TransferError("Enter an amount greater than zero.")
    if sender_id == recipient_id:
        raise TransferError("Choose a different account to receive the funds.")

    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            """SELECT recipient_id, amount_cents FROM transfers
               WHERE sender_id = ? AND request_id = ?""",
            (sender_id, request_id),
        ).fetchone()
        if existing is not None:
            if (existing["recipient_id"], existing["amount_cents"]) != (recipient_id, amount_cents):
                raise TransferError("This form was already submitted. Review the details and submit again.")
            return

        recipient = db.execute("SELECT id FROM accounts WHERE id = ?", (recipient_id,)).fetchone()
        if recipient is None:
            raise TransferError("Choose an available recipient account.")

        debit = db.execute(
            """UPDATE accounts SET balance_cents = balance_cents - ?
               WHERE id = ? AND balance_cents >= ?""",
            (amount_cents, sender_id, amount_cents),
        )
        if debit.rowcount != 1:
            raise TransferError("Your balance is too low for this transfer.")

        db.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient_id),
        )
        db.execute(
            """INSERT INTO transfers (sender_id, recipient_id, amount_cents, request_id)
               VALUES (?, ?, ?, ?)""",
            (sender_id, recipient_id, amount_cents, request_id),
        )


def render_profile(error=None, recipient_id="", amount=""):
    db = get_db()
    account = db.execute("SELECT * FROM accounts WHERE id = ?", (DEMO_ACCOUNT_ID,)).fetchone()
    recipients = db.execute(
        "SELECT id, name FROM accounts WHERE id <> ? ORDER BY name", (DEMO_ACCOUNT_ID,)
    ).fetchall()
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return render_template(
        "user.html",
        account=account,
        recipients=recipients,
        csrf_token=session["csrf_token"],
        request_id=secrets.token_hex(16),
        error=error,
        selected_recipient=recipient_id,
        amount=amount,
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    return render_profile()


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "GET":
        return redirect(url_for("user"))

    csrf_token = session.get("csrf_token")
    submitted_token = request.form.get("csrf_token", "")
    if not csrf_token or not secrets.compare_digest(csrf_token.encode(), submitted_token.encode()):
        abort(400, description="Open the profile page and submit the transfer form again.")

    recipient_id = request.form.get("recipient_id", "")
    amount = request.form.get("amount", "")
    request_id = request.form.get("request_id", "")
    try:
        if not REQUEST_ID_PATTERN.fullmatch(request_id):
            raise TransferError("Open a new transfer form and try again.")
        if not re.fullmatch(r"[1-9][0-9]{0,17}", recipient_id):
            raise TransferError("Choose an available recipient account.")
        amount_cents = parse_amount(amount)
        transfer_funds(get_db(), DEMO_ACCOUNT_ID, int(recipient_id), amount_cents, request_id)
    except TransferError as error:
        return render_profile(str(error), recipient_id, amount), 400

    flash(f"Transfer of {format_usd(amount_cents)} complete.")
    return redirect(url_for("user"), code=303)


if __name__ == "__main__":
    app.run()

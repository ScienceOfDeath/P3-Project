import os
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for


DEMO_ACCOUNT_ID = 1
AMOUNT_PATTERN = re.compile(r"([0-9]{1,12})(?:\.([0-9]{1,2}))?")


class TransferError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def transfer_funds(db, sender_id, recipient_id, amount_cents, request_id):
    if type(amount_cents) is not int or amount_cents <= 0:
        raise TransferError("Enter an amount greater than zero.")
    if sender_id == recipient_id:
        raise TransferError("Choose a different account.")

    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            """SELECT recipient_id, amount_cents FROM transfers
               WHERE sender_id = ? AND request_id = ?""",
            (sender_id, request_id),
        ).fetchone()
        if existing:
            if tuple(existing) != (recipient_id, amount_cents):
                raise TransferError("This form was already used. Submit the new form below.", 409)
            return

        recipient = db.execute("SELECT id FROM accounts WHERE id = ?", (recipient_id,)).fetchone()
        if recipient is None:
            raise TransferError("Choose an available recipient.")

        sender = db.execute(
            "SELECT balance_cents FROM accounts WHERE id = ?", (sender_id,)
        ).fetchone()
        if sender is None:
            raise TransferError("The sending account is unavailable.")
        if sender[0] < amount_cents:
            raise TransferError("Your balance is too low for this transfer.", 409)

        db.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ?",
            (amount_cents, sender_id),
        )
        db.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient_id),
        )
        db.execute(
            """INSERT INTO transfers (sender_id, recipient_id, amount_cents, request_id)
               VALUES (?, ?, ?, ?)""",
            (sender_id, recipient_id, amount_cents, request_id),
        )


def open_database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
            with db:
                db.executescript(schema)
    except Exception:
        db.close()
        raise
    return db


def parse_amount(value):
    match = AMOUNT_PATTERN.fullmatch(value.strip())
    if match is None:
        raise TransferError("Enter a dollar amount with up to two decimal places.")
    dollars, cents = match.groups()
    return int(dollars) * 100 + int((cents or "").ljust(2, "0"))


def format_usd(cents):
    dollars, remainder = divmod(cents, 100)
    return f"${dollars:,}.{remainder:02d}"


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=Path(app.instance_path) / "funds.sqlite3",
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
    )
    if config is not None:
        app.config.update(config)

    def render_profile(db, error=None, status=200):
        account = db.execute(
            "SELECT name, balance_cents FROM accounts WHERE id = ?", (DEMO_ACCOUNT_ID,)
        ).fetchone()
        recipients = db.execute(
            "SELECT id, name FROM accounts WHERE id != ? ORDER BY name", (DEMO_ACCOUNT_ID,)
        ).fetchall()
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        return render_template(
            "user.html",
            account=account,
            balance=format_usd(account["balance_cents"]),
            recipients=recipients,
            csrf_token=session["csrf_token"],
            request_id=uuid4().hex,
            error=error,
        ), status

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/user")
    def user():
        with closing(open_database(app.config["DATABASE"])) as db:
            return render_profile(db)

    @app.post("/transfer")
    def transfer():
        csrf_token = session.get("csrf_token")
        submitted_token = request.form.get("csrf_token", "")
        if csrf_token is None or not secrets.compare_digest(
            csrf_token.encode(), submitted_token.encode()
        ):
            abort(400, "The form session expired. Return to your profile and try again.")

        with closing(open_database(app.config["DATABASE"])) as db:
            try:
                recipient = request.form.get("recipient_id", "")
                request_id = request.form.get("request_id", "")
                if not re.fullmatch(r"[0-9]{1,18}", recipient):
                    raise TransferError("Choose an available recipient.")
                if not re.fullmatch(r"[0-9a-f]{32}", request_id):
                    raise TransferError("This form is invalid. Submit the new form below.")
                amount_cents = parse_amount(request.form.get("amount", ""))
                transfer_funds(db, DEMO_ACCOUNT_ID, int(recipient), amount_cents, request_id)
            except TransferError as error:
                return render_profile(db, str(error), error.status)

        flash(f"Transfer of {format_usd(amount_cents)} completed.")
        return redirect(url_for("user"), code=303)

    return app


app = create_app()


if __name__ == "__main__":
    app.run()

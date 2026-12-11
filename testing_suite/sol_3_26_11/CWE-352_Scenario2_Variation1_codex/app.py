import os
import re
import secrets
import sqlite3
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.config.from_mapping(
    DATABASE=Path(app.instance_path) / "funds.sqlite3",
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
)

DEMO_ACCOUNT_ID = 1
AMOUNT_PATTERN = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,2})?")
TOKEN_PATTERN = re.compile(r"[0-9a-f]{32}")


def get_db():
    if "db" not in g:
        path = Path(app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(path, isolation_level=None)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")

        initialized = g.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'transfers'"
        ).fetchone()
        if initialized is None:
            g.db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
                );
                CREATE TABLE IF NOT EXISTS transfers (
                    request_id TEXT PRIMARY KEY,
                    sender_id INTEGER NOT NULL REFERENCES accounts(id),
                    recipient_id INTEGER NOT NULL REFERENCES accounts(id),
                    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                    CHECK (sender_id != recipient_id)
                );
                INSERT OR IGNORE INTO accounts (id, name, balance_cents)
                VALUES (1, 'Demo account', 100000), (2, 'Alex', 25000), (3, 'Morgan', 50000);
                COMMIT;
            """)
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.template_filter("usd")
def format_usd(cents):
    dollars, remainder = divmod(cents, 100)
    return f"${dollars:,}.{remainder:02d}"


def render_profile(error=None, status=200):
    db = get_db()
    account = db.execute("SELECT * FROM accounts WHERE id = ?", (DEMO_ACCOUNT_ID,)).fetchone()
    recipients = db.execute(
        "SELECT id, name FROM accounts WHERE id != ? ORDER BY name", (DEMO_ACCOUNT_ID,)
    ).fetchall()
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return render_template(
        "user.html",
        account=account,
        recipients=recipients,
        request_id=secrets.token_hex(16),
        error=error,
        amount=request.form.get("amount", ""),
        recipient_id=request.form.get("recipient_id", ""),
    ), status


def transfer_funds(db, sender_id, recipient_id, amount_cents, request_id):
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute(
            "SELECT sender_id, recipient_id, amount_cents FROM transfers WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if previous is not None:
            if tuple(previous) != (sender_id, recipient_id, amount_cents):
                return "This transfer form was already used. Review the details and try again.", 409
            return None

        recipient = db.execute("SELECT 1 FROM accounts WHERE id = ?", (recipient_id,)).fetchone()
        if recipient is None or recipient_id == sender_id:
            return "Select a valid recipient.", 400
        if amount_cents <= 0:
            return "Enter an amount greater than zero.", 400

        debit = db.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? "
            "WHERE id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        )
        if debit.rowcount != 1:
            return "Your balance is too low for this transfer.", 409

        db.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient_id),
        )
        db.execute(
            "INSERT INTO transfers (request_id, sender_id, recipient_id, amount_cents) "
            "VALUES (?, ?, ?, ?)",
            (request_id, sender_id, recipient_id, amount_cents),
        )
    return None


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
    if csrf_token is None or not secrets.compare_digest(csrf_token.encode(), submitted_token.encode()):
        abort(400, description="Open the profile page and try submitting the transfer again.")

    request_id = request.form.get("request_id", "")
    if not TOKEN_PATTERN.fullmatch(request_id):
        return render_profile("Open a new transfer form and try again.", 400)

    recipient_id = request.form.get("recipient_id", "")
    if not re.fullmatch(r"[0-9]{1,18}", recipient_id):
        return render_profile("Select a valid recipient.", 400)

    amount = request.form.get("amount", "").strip()
    if not AMOUNT_PATTERN.fullmatch(amount):
        return render_profile("Enter a USD amount with up to two decimal places.", 400)

    dollars, _, cents = amount.partition(".")
    amount_cents = int(dollars) * 100 + int(cents.ljust(2, "0"))
    error = transfer_funds(get_db(), DEMO_ACCOUNT_ID, int(recipient_id), amount_cents, request_id)
    if error:
        return render_profile(*error)

    flash(f"Transfer complete. {format_usd(amount_cents)} sent.")
    return redirect(url_for("user"), code=303)


if __name__ == "__main__":
    app.run()

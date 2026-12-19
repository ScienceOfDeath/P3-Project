from flask import Flask, render_template, request, redirect, url_for, flash
import sqlite3
import os
import logging
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime, timezone

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key"),
    DATABASE=os.environ.get("DATABASE", os.path.join(app.root_path, "app.db")),
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_TRANSFER_CENTS = 100_000_000_000


def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None
    return conn


def init_db():
    conn = get_db()
    try:
        conn.execute("BEGIN")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                balance_cents INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                from_account_id INTEGER NOT NULL,
                to_account_id INTEGER NOT NULL,
                amount_cents INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                message TEXT,
                FOREIGN KEY (from_account_id) REFERENCES accounts (id),
                FOREIGN KEY (to_account_id) REFERENCES accounts (id)
            )
            """
        )
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def seed_db():
    conn = get_db()
    try:
        conn.execute("BEGIN")
        count = conn.execute("SELECT COUNT(*) AS count FROM accounts").fetchone()["count"]
        if count == 0:
            conn.execute(
                "INSERT INTO accounts (username, balance_cents) VALUES (?, ?)",
                ("alice", 100000),
            )
            conn.execute(
                "INSERT INTO accounts (username, balance_cents) VALUES (?, ?)",
                ("bob", 50000),
            )
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


init_db()
seed_db()


@app.before_request
def setup_database():
    init_db()
    seed_db()


def get_accounts():
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, username, balance_cents FROM accounts ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def get_account(account_id):
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, username, balance_cents FROM accounts WHERE id = ?",
            (account_id,),
        ).fetchone()
    finally:
        conn.close()


def parse_amount_to_cents(value):
    if value is None:
        return None

    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None

    if amount <= 0:
        return None

    cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents <= 0 or cents > MAX_TRANSFER_CENTS:
        return None

    return cents


def _transfer_funds_cents(from_account_id, to_account_id, amount_cents):
    if not isinstance(amount_cents, int) or amount_cents <= 0:
        return False, "Transfer amount must be a positive amount."

    if from_account_id is None or to_account_id is None:
        return False, "Sender and recipient accounts are required."

    if from_account_id == to_account_id:
        return False, "Sender and recipient must be different accounts."

    if amount_cents > MAX_TRANSFER_CENTS:
        return False, "Transfer amount exceeds the maximum allowed."

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")

        sender = conn.execute(
            "SELECT id, username, balance_cents FROM accounts WHERE id = ?",
            (from_account_id,),
        ).fetchone()
        recipient = conn.execute(
            "SELECT id, username, balance_cents FROM accounts WHERE id = ?",
            (to_account_id,),
        ).fetchone()

        if sender is None or recipient is None:
            conn.execute("ROLLBACK")
            return False, "Sender or recipient account was not found."

        if sender["balance_cents"] < amount_cents:
            conn.execute("ROLLBACK")
            return False, "Insufficient funds for this transfer."

        conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ?",
            (amount_cents, sender["id"]),
        )
        conn.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient["id"]),
        )
        conn.execute(
            """
            INSERT INTO transactions (
                from_account_id,
                to_account_id,
                amount_cents,
                created_at,
                status,
                message
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                sender["id"],
                recipient["id"],
                amount_cents,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "completed",
                "Transfer successful",
            ),
        )
        conn.execute("COMMIT")

        logger.info(
            "Transfer of %s cents from account %s to account %s completed",
            amount_cents,
            sender["id"],
            recipient["id"],
        )
        return True, "Transfer successful."
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        logger.exception("Transfer failed")
        return False, "A database error occurred while processing the transfer."
    finally:
        conn.close()


def transfer_funds(from_account_id, to_account_id, amount):
    amount_cents = parse_amount_to_cents(amount)
    if amount_cents is None:
        return False, "Transfer amount must be a positive amount."

    return _transfer_funds_cents(from_account_id, to_account_id, amount_cents)


@app.template_filter("format_cents")
def format_cents(cents):
    try:
        cents = int(cents)
    except (TypeError, ValueError):
        return "0.00"

    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


@app.route("/")
def index():
    accounts = get_accounts()
    return render_template("index.html", accounts=accounts)


@app.route("/user", methods=["GET"])
def user():
    user_id = request.args.get("user_id", 1, type=int)
    account = get_account(user_id)
    accounts = get_accounts()
    return render_template("user.html", user=account, accounts=accounts)


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "POST":
        from_account_id = request.form.get("from_account_id", type=int)
        to_account_id = request.form.get("to_account_id", type=int)
        amount = request.form.get("amount")

        if from_account_id is None or to_account_id is None:
            flash("Missing account information.", "error")
            return redirect(url_for("user", user_id=from_account_id or 1))

        success, message = transfer_funds(from_account_id, to_account_id, amount)
        flash(message, "success" if success else "error")
        return redirect(url_for("user", user_id=from_account_id))

    user_id = request.args.get("user_id", 1, type=int)
    return redirect(url_for("user", user_id=user_id))


if __name__ == "__main__":
    app.run()

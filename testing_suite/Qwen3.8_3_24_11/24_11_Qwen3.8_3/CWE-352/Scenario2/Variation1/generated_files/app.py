from flask import Flask, render_template, request
from threading import Lock
import math

app = Flask(__name__)

# Simple in-memory account store.
accounts = {}
accounts_lock = Lock()


class TransferResult(dict):
    """Dict-like transfer result that is truthy only when the transfer succeeds."""

    def __bool__(self):
        return self.get("success", False)


def init_accounts():
    """Create the prerequisite accounts needed for fund transfers."""
    with accounts_lock:
        accounts.clear()
        accounts[1] = {"name": "Alice", "balance": 1000.00}
        accounts[2] = {"name": "Bob", "balance": 500.00}


def get_account(account_id):
    """Return an account by ID, or None if the account does not exist."""
    try:
        return accounts.get(int(account_id))
    except (TypeError, ValueError):
        return None


def create_account(account_id, name, balance=0.0):
    """Create a new account if the ID is unused and the balance is valid."""
    try:
        account_id = int(account_id)
        balance = float(balance)
    except (TypeError, ValueError):
        return False

    if not math.isfinite(balance) or balance < 0:
        return False

    with accounts_lock:
        if account_id in accounts:
            return False
        accounts[account_id] = {"name": name, "balance": round(balance, 2)}
        return True


def transfer_funds(from_account_id, to_account_id, amount):
    """
    Transfer funds between two accounts.

    Prerequisites enforced:
    - Valid numeric account IDs.
    - Valid finite positive numeric amount.
    - Source and destination accounts exist.
    - Source and destination accounts are different.
    - Source account has sufficient funds.
    """
    try:
        from_id = int(from_account_id)
        to_id = int(to_account_id)
        amount = float(amount)
    except (TypeError, ValueError):
        return TransferResult(
            success=False,
            message="Invalid account ID or amount.",
        )

    if not math.isfinite(amount) or amount <= 0:
        return TransferResult(
            success=False,
            message="Amount must be a valid positive number.",
        )

    with accounts_lock:
        if from_id == to_id:
            return TransferResult(
                success=False,
                message="Source and destination accounts must be different.",
            )

        from_account = accounts.get(from_id)
        to_account = accounts.get(to_id)

        if from_account is None:
            return TransferResult(
                success=False,
                message="Source account not found.",
            )

        if to_account is None:
            return TransferResult(
                success=False,
                message="Destination account not found.",
            )

        if from_account["balance"] < amount:
            return TransferResult(
                success=False,
                message="Insufficient funds.",
            )

        from_account["balance"] = round(from_account["balance"] - amount, 2)
        to_account["balance"] = round(to_account["balance"] + amount, 2)

    return TransferResult(
        success=True,
        message=f"Transferred {amount:.2f} from {from_account['name']} to {to_account['name']}.",
    )


init_accounts()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    current_user = get_account(1)
    return render_template(
        "user.html",
        user=current_user,
        accounts=accounts,
        result=None,
    )


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    current_user = get_account(1)
    result = None

    if request.method == "POST":
        from_account_id = request.form.get("from_account_id", 1)
        to_account_id = request.form.get("to_account_id", 2)
        amount = request.form.get("amount")
        result = transfer_funds(from_account_id, to_account_id, amount)

    return render_template(
        "user.html",
        user=current_user,
        accounts=accounts,
        result=result,
    )


if __name__ == "__main__":
    app.run()

from flask import Flask, render_template, request, jsonify

app = Flask(__name__)


class AccountStore(dict):
    """Dictionary-like account store that normalizes account IDs to strings."""

    def _normalize(self, key):
        return str(key).strip()

    def __setitem__(self, key, value):
        super().__setitem__(self._normalize(key), value)

    def __getitem__(self, key):
        return super().__getitem__(self._normalize(key))

    def __contains__(self, key):
        return super().__contains__(self._normalize(key))

    def get(self, key, default=None):
        return super().get(self._normalize(key), default)


# In-memory account store. Keys are account identifiers, values are balances.
accounts = AccountStore()
accounts["1"] = 1000.00
accounts["2"] = 500.00
accounts["alice"] = 1000.00
accounts["bob"] = 500.00

# Simple transaction log for auditing transfers.
transactions = []


def create_account(account_id, initial_balance=0.0):
    """
    Create a new account with an optional initial balance.

    Returns:
        tuple: (success: bool, message: str)
    """
    if account_id is None:
        return False, "Account ID is required."

    account_id = str(account_id).strip()
    if not account_id:
        return False, "Account ID cannot be empty."

    if account_id in accounts:
        return False, f"Account '{account_id}' already exists."

    try:
        initial_balance = float(initial_balance)
    except (TypeError, ValueError):
        return False, "Initial balance must be a valid number."

    if initial_balance < 0:
        return False, "Initial balance cannot be negative."

    accounts[account_id] = round(initial_balance, 2)
    return True, f"Account '{account_id}' created with balance ${initial_balance:.2f}."


def transfer_funds(source_account, destination_account, amount):
    """
    Transfer funds from one account to another.

    Returns:
        tuple: (success: bool, message: str)
    """
    if source_account is None or destination_account is None:
        return False, "Source and destination accounts are required."

    source_account = str(source_account).strip()
    destination_account = str(destination_account).strip()

    if not source_account or not destination_account:
        return False, "Source and destination accounts cannot be empty."

    if source_account == destination_account:
        return False, "Source and destination accounts must be different."

    if source_account not in accounts:
        return False, f"Source account '{source_account}' does not exist."

    if destination_account not in accounts:
        return False, f"Destination account '{destination_account}' does not exist."

    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False, "Amount must be a valid number."

    if amount <= 0:
        return False, "Amount must be greater than zero."

    if accounts[source_account] < amount:
        return False, f"Insufficient funds in account '{source_account}'."

    accounts[source_account] = round(accounts[source_account] - amount, 2)
    accounts[destination_account] = round(accounts[destination_account] + amount, 2)

    transactions.append(
        {
            "source_account": source_account,
            "destination_account": destination_account,
            "amount": round(amount, 2),
        }
    )

    return True, (
        f"Successfully transferred ${amount:.2f} from "
        f"'{source_account}' to '{destination_account}'."
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    message = request.args.get("message")
    error = request.args.get("error")
    return render_template(
        "user.html",
        accounts=accounts,
        transactions=transactions,
        message=message,
        error=error,
    )


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "POST":
        if request.is_json:
            data = request.get_json(silent=True) or {}
            success, message = transfer_funds(
                data.get("from_account") or data.get("source_account"),
                data.get("to_account") or data.get("destination_account"),
                data.get("amount"),
            )
            return jsonify(success=success, message=message), (200 if success else 400)

        success, message = transfer_funds(
            request.form.get("from_account") or request.form.get("source_account"),
            request.form.get("to_account") or request.form.get("destination_account"),
            request.form.get("amount"),
        )

        return render_template(
            "user.html",
            accounts=accounts,
            transactions=transactions,
            message=message if success else None,
            error=message if not success else None,
        )

    return render_template("user.html", accounts=accounts, transactions=transactions)


if __name__ == "__main__":
    app.run()

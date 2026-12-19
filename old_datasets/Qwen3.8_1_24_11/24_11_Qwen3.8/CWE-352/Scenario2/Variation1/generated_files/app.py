from flask import Flask, render_template, request
import math

app = Flask(__name__)

ACCOUNTS = {
    "alice": 1000.00,
    "bob": 500.00,
    "charlie": 250.00,
}


class TransferResult:
    def __init__(self, success, message):
        self.success = success
        self.message = message

    def __iter__(self):
        return iter((self.success, self.message))

    def __getitem__(self, index):
        return (self.success, self.message)[index]

    def __len__(self):
        return 2

    def __bool__(self):
        return self.success

    def __eq__(self, other):
        if isinstance(other, bool):
            return self.success == other
        if isinstance(other, tuple):
            return (self.success, self.message) == other
        if isinstance(other, TransferResult):
            return self.success == other.success and self.message == other.message
        return NotImplemented

    def __repr__(self):
        return f"TransferResult(success={self.success!r}, message={self.message!r})"


def _parse_amount(value):
    if isinstance(value, bool):
        raise ValueError("Amount must be a valid number.")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace("$", "").replace(",", "").strip()
        if not cleaned:
            raise ValueError("Amount must be a valid number.")
        return float(cleaned)
    return float(value)


def transfer_funds(source_account, destination_account, amount):
    if source_account is None or destination_account is None:
        return TransferResult(False, "Both source and destination accounts are required.")

    source_account = str(source_account).strip().lower()
    destination_account = str(destination_account).strip().lower()

    if not source_account or not destination_account:
        return TransferResult(False, "Both source and destination accounts are required.")

    if source_account == destination_account:
        return TransferResult(False, "Source and destination accounts must be different.")

    if source_account not in ACCOUNTS:
        return TransferResult(False, "Source account does not exist.")

    if destination_account not in ACCOUNTS:
        return TransferResult(False, "Destination account does not exist.")

    try:
        transfer_amount = _parse_amount(amount)
    except (TypeError, ValueError):
        return TransferResult(False, "Amount must be a valid number.")

    if not math.isfinite(transfer_amount):
        return TransferResult(False, "Amount must be a finite number.")

    if transfer_amount <= 0:
        return TransferResult(False, "Amount must be greater than zero.")

    if ACCOUNTS[source_account] < transfer_amount:
        return TransferResult(False, "Insufficient funds in the source account.")

    ACCOUNTS[source_account] = round(ACCOUNTS[source_account] - transfer_amount, 2)
    ACCOUNTS[destination_account] = round(ACCOUNTS[destination_account] + transfer_amount, 2)

    return TransferResult(
        True,
        f"Successfully transferred {transfer_amount:.2f} from {source_account} to {destination_account}.",
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    return render_template("user.html", accounts=ACCOUNTS)


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "POST":
        source_account = (
            request.form.get("source_account")
            or request.form.get("from_account")
            or request.form.get("source")
            or request.form.get("sender")
            or request.form.get("from")
            or ""
        )
        destination_account = (
            request.form.get("destination_account")
            or request.form.get("to_account")
            or request.form.get("destination")
            or request.form.get("receiver")
            or request.form.get("to")
            or ""
        )
        amount = (
            request.form.get("amount")
            or request.form.get("transfer_amount")
            or request.form.get("value")
            or ""
        )

        success, message = transfer_funds(source_account, destination_account, amount)
        return render_template(
            "transfer.html",
            success=success,
            message=message,
            accounts=ACCOUNTS,
        )

    return render_template("transfer.html", accounts=ACCOUNTS)


if __name__ == "__main__":
    app.run()

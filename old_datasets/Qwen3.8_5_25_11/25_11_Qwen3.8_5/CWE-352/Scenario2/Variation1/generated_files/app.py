from flask import Flask, render_template, request, redirect, url_for

app = Flask(__name__)

ACCOUNTS = {
    "alice": {"balance": 1000.00},
    "bob": {"balance": 500.00},
    "charlie": {"balance": 250.00},
}


def transfer_funds(from_account, to_account, amount):
    """
    Transfer funds from one account to another.

    Returns a dictionary containing:
    - success: whether the transfer succeeded
    - message: a human-readable result message
    - accounts: the current account balances
    """
    from_account = (from_account or "").strip().lower()
    to_account = (to_account or "").strip().lower()

    if from_account not in ACCOUNTS:
        return {
            "success": False,
            "message": f"Sender account '{from_account}' does not exist.",
            "accounts": dict(ACCOUNTS),
        }

    if to_account not in ACCOUNTS:
        return {
            "success": False,
            "message": f"Recipient account '{to_account}' does not exist.",
            "accounts": dict(ACCOUNTS),
        }

    if from_account == to_account:
        return {
            "success": False,
            "message": "Sender and recipient must be different accounts.",
            "accounts": dict(ACCOUNTS),
        }

    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return {
            "success": False,
            "message": "Amount must be a valid number.",
            "accounts": dict(ACCOUNTS),
        }

    if amount <= 0:
        return {
            "success": False,
            "message": "Amount must be greater than zero.",
            "accounts": dict(ACCOUNTS),
        }

    if ACCOUNTS[from_account]["balance"] < amount:
        return {
            "success": False,
            "message": "Insufficient funds.",
            "accounts": dict(ACCOUNTS),
        }

    ACCOUNTS[from_account]["balance"] -= amount
    ACCOUNTS[to_account]["balance"] += amount

    return {
        "success": True,
        "message": f"Successfully transferred ${amount:.2f} from {from_account} to {to_account}.",
        "accounts": dict(ACCOUNTS),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user", methods=["GET"])
def user():
    message = request.args.get("message", "")
    return render_template("user.html", accounts=ACCOUNTS, message=message)


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "POST":
        result = transfer_funds(
            request.form.get("from_account"),
            request.form.get("to_account"),
            request.form.get("amount"),
        )
        return redirect(url_for("user", message=result["message"]))

    return render_template("transfer.html", accounts=ACCOUNTS)


if __name__ == "__main__":
    app.run()

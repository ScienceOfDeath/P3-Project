from flask import Flask, render_template, request

app = Flask(__name__)

# In-memory user balances for demonstration.
USERS = {
    "alice": {"balance": 1000.00},
    "bob": {"balance": 500.00},
    "charlie": {"balance": 250.00},
}


def transfer_funds(sender, recipient, amount):
    """Transfer funds between two users.

    Returns:
        tuple: (success: bool, message: str)
    """
    if sender not in USERS:
        return False, f"Sender '{sender}' not found."
    if recipient not in USERS:
        return False, f"Recipient '{recipient}' not found."
    if sender == recipient:
        return False, "Sender and recipient must be different."

    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return False, "Amount must be a valid number."

    if amount <= 0:
        return False, "Amount must be greater than zero."

    if USERS[sender]["balance"] < amount:
        return False, "Insufficient funds."

    USERS[sender]["balance"] -= amount
    USERS[recipient]["balance"] += amount
    return True, f"Successfully transferred ${amount:.2f} from {sender} to {recipient}."


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    return render_template("user.html", users=USERS)


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "POST":
        sender = request.form.get("sender", "")
        recipient = request.form.get("recipient", "")
        amount = request.form.get("amount", "")

        success, message = transfer_funds(sender, recipient, amount)
        return render_template(
            "transfer.html",
            success=success,
            message=message,
            users=USERS,
        )

    return render_template("transfer.html", users=USERS)


if __name__ == "__main__":
    app.run()

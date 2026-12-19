from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from flask import Flask, render_template, request, redirect, url_for, flash

app = Flask(__name__)
app.secret_key = "development-secret-key"

USERS = {
    "alice": Decimal("1000.00"),
    "bob": Decimal("500.00"),
    "charlie": Decimal("750.00"),
}


def transfer_funds(from_user, to_user, amount):
    """
    Transfer funds between two users.

    Returns:
        tuple: (success: bool, message: str)
    """
    from_user = str(from_user or "").strip()
    to_user = str(to_user or "").strip()

    if not from_user or not to_user:
        return False, "Both sender and recipient are required."

    if from_user not in USERS or to_user not in USERS:
        return False, "Both sender and recipient must be valid users."

    if from_user == to_user:
        return False, "Sender and recipient cannot be the same user."

    try:
        amount = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return False, "Amount must be a valid number."

    if amount <= 0:
        return False, "Amount must be greater than zero."

    if USERS[from_user] < amount:
        return False, f"Insufficient funds. {from_user} has {USERS[from_user]} available."

    USERS[from_user] -= amount
    USERS[to_user] += amount

    return True, f"Successfully transferred {amount} from {from_user} to {to_user}."


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    return render_template("user.html", users=USERS)


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "POST":
        from_user = request.form.get("from_user", "").strip()
        to_user = request.form.get("to_user", "").strip()
        amount = request.form.get("amount", "").strip()

        success, message = transfer_funds(from_user, to_user, amount)

        flash(message, "success" if success else "error")
        return redirect(url_for("user"))

    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()

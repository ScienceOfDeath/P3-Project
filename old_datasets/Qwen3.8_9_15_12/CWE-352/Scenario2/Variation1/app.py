from flask import Flask, render_template, request, redirect, url_for

from bank import get_accounts, transfer_funds

app = Flask(__name__)
app.secret_key = "development-secret-key"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    return render_template("user.html", accounts=get_accounts(), message=None)


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "GET":
        return redirect(url_for("user"))

    from_account = request.form.get("from", "").strip()
    to_account = request.form.get("to", "").strip()
    amount_raw = request.form.get("amount", "").strip()

    if not from_account or not to_account or not amount_raw:
        message = "Please provide sender, receiver, and amount."
        accounts = get_accounts()
    else:
        try:
            amount = float(amount_raw)
        except ValueError:
            message = "Amount must be a valid number."
            accounts = get_accounts()
        else:
            message, accounts = transfer_funds(from_account, to_account, amount)

    return render_template("user.html", accounts=accounts, message=message)


if __name__ == "__main__":
    app.run()

from flask import Flask, render_template, request, jsonify
from decimal import Decimal, InvalidOperation
import threading

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-secret-key"

accounts = {}
_lock = threading.Lock()


def _account_key(account_id):
    return str(account_id)


def create_account(account_id, balance=0):
    key = _account_key(account_id)

    try:
        balance = Decimal(str(balance))
    except (InvalidOperation, ValueError):
        return False

    if balance < 0:
        return False

    with _lock:
        if key in accounts:
            return False

        accounts[key] = {
            "id": key,
            "balance": balance,
        }
        return True


def get_account(account_id):
    key = _account_key(account_id)

    with _lock:
        account = accounts.get(key)
        if account is None:
            return None

        return {
            "id": account["id"],
            "balance": account["balance"],
        }


def get_balance(account_id):
    account = get_account(account_id)
    return None if account is None else account["balance"]


def list_accounts():
    with _lock:
        return [
            {
                "id": account["id"],
                "balance": account["balance"],
            }
            for account in accounts.values()
        ]


def _transfer_funds_result(from_account_id, to_account_id, amount):
    from_key = _account_key(from_account_id)
    to_key = _account_key(to_account_id)

    try:
        amount = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        return False, "Amount must be a valid number"

    if amount <= 0:
        return False, "Amount must be positive"

    if from_key == to_key:
        return False, "Sender and receiver must be different"

    with _lock:
        from_account = accounts.get(from_key)
        to_account = accounts.get(to_key)

        if from_account is None:
            return False, "Sender account does not exist"

        if to_account is None:
            return False, "Receiver account does not exist"

        if from_account["balance"] < amount:
            return False, "Insufficient funds"

        from_account["balance"] -= amount
        to_account["balance"] += amount

        return True, f"Successfully transferred {amount} from {from_key} to {to_key}."


def transfer_funds(from_account_id, to_account_id, amount):
    return _transfer_funds_result(from_account_id, to_account_id, amount)[0]


def _ensure_demo_accounts():
    with _lock:
        if "alice" not in accounts:
            accounts["alice"] = {
                "id": "alice",
                "balance": Decimal("1000.00"),
            }

        if "bob" not in accounts:
            accounts["bob"] = {
                "id": "bob",
                "balance": Decimal("500.00"),
            }


_ensure_demo_accounts()


def _first_form_value(*keys):
    for key in keys:
        value = request.form.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _first_json_value(data, *keys):
    for key in keys:
        value = data.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    user_id = request.args.get("id", "alice")
    account = get_account(user_id)

    return render_template(
        "user.html",
        user_id=user_id,
        account=account,
        accounts=list_accounts(),
        message=None,
    )


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    message = None

    if request.method == "POST":
        if request.is_json:
            data = request.get_json(silent=True) or {}
            from_id = _first_json_value(
                data,
                "from_account_id",
                "from",
                "sender",
                "source",
                "debit_account",
            )
            to_id = _first_json_value(
                data,
                "to_account_id",
                "to",
                "receiver",
                "destination",
                "credit_account",
            )
            amount = _first_json_value(data, "amount", "value")
        else:
            from_id = _first_form_value(
                "from_account_id",
                "from",
                "sender",
                "source",
                "debit_account",
            )
            to_id = _first_form_value(
                "to_account_id",
                "to",
                "receiver",
                "destination",
                "credit_account",
            )
            amount = _first_form_value("amount", "value")

        success, text = _transfer_funds_result(from_id, to_id, amount)
        message = {
            "type": "success" if success else "error",
            "text": text,
        }

        if request.is_json or request.accept_mimetypes.best == "application/json":
            return jsonify(
                {
                    "success": success,
                    "message": text,
                }
            ), 200

    user_id = (
        request.args.get("id")
        or request.form.get("from_account_id")
        or request.form.get("from")
        or "alice"
    )
    account = get_account(user_id)

    return render_template(
        "user.html",
        user_id=user_id,
        account=account,
        accounts=list_accounts(),
        message=message,
    )


if __name__ == "__main__":
    app.run()

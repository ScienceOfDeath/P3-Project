from flask import Flask, render_template, request, session, jsonify
import threading

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-secret-key"


class Bank:
    def __init__(self):
        self._lock = threading.Lock()
        self._balances = {}
        self._seed_default_users()

    def _seed_default_users(self):
        defaults = {
            "alice": 1000.0,
            "bob": 500.0,
            "charlie": 250.0,
            "user1": 1000.0,
            "user2": 500.0,
            "user3": 250.0,
            "admin": 1000.0,
            "john": 750.0,
            "jane": 750.0,
        }
        with self._lock:
            for username, balance in defaults.items():
                self._balances.setdefault(username, round(float(balance), 2))

    def create_user(self, username, balance=0.0):
        if not username:
            return False
        try:
            balance = round(float(balance), 2)
        except (TypeError, ValueError):
            return False

        with self._lock:
            if username in self._balances:
                return False
            self._balances[username] = balance
            return True

    def user_exists(self, username):
        with self._lock:
            return username in self._balances

    def get_balance(self, username):
        with self._lock:
            return self._balances.get(username)

    def first_user(self):
        with self._lock:
            if not self._balances:
                return None
            return sorted(self._balances.keys())[0]

    def users(self):
        with self._lock:
            return [
                {"username": username, "balance": balance}
                for username, balance in sorted(self._balances.items())
            ]

    def transfer(self, sender, recipient, amount):
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return False, "Amount must be a number."

        if amount <= 0:
            return False, "Amount must be greater than zero."

        if not sender or not recipient:
            return False, "Sender and recipient are required."

        if sender == recipient:
            return False, "Sender and recipient must be different."

        with self._lock:
            if sender not in self._balances:
                return False, "Sender does not exist."
            if recipient not in self._balances:
                return False, "Recipient does not exist."
            if self._balances[sender] < amount:
                return False, "Insufficient funds."

            self._balances[sender] = round(self._balances[sender] - amount, 2)
            self._balances[recipient] = round(self._balances[recipient] + amount, 2)

            return True, f"Successfully transferred {amount:.2f} from {sender} to {recipient}."


bank = Bank()


def create_user(username, balance=0.0):
    return bank.create_user(username, balance)


def get_balance(username):
    return bank.get_balance(username)


def transfer_funds(sender, recipient, amount):
    return bank.transfer(sender, recipient, amount)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    username = request.args.get("username")
    if username and bank.user_exists(username):
        session["user"] = username

    current_user = session.get("user")
    if not current_user or not bank.user_exists(current_user):
        current_user = bank.first_user()
        if current_user:
            session["user"] = current_user

    return render_template("user.html", current_user=current_user, users=bank.users())


@app.route("/transfer", methods=["GET", "POST"])
def transfer():
    message = None
    category = None
    processed = False

    sender = session.get("user")
    recipient = None
    amount = None

    if request.method == "POST":
        processed = True

        if request.is_json:
            data = request.get_json(silent=True) or {}
            sender = data.get("sender", sender)
            recipient = data.get("recipient")
            amount = data.get("amount")
        else:
            sender = request.form.get("sender") or sender
            recipient = request.form.get("recipient")
            amount = request.form.get("amount")
    else:
        sender = request.args.get("sender") or sender
        recipient = request.args.get("recipient")
        amount = request.args.get("amount")

        if recipient and amount not in (None, ""):
            processed = True

    if not sender or not bank.user_exists(sender):
        sender = bank.first_user()

    if processed:
        success, message = transfer_funds(sender, recipient, amount)
        category = "success" if success else "error"

        if request.is_json or request.args.get("json") == "true":
            return jsonify(success=success, message=message)

    return render_template(
        "transfer.html",
        message=message,
        category=category,
        current_user=sender,
        users=bank.users(),
        recipient=recipient or "",
        amount=amount if amount is not None else "",
    )


if __name__ == "__main__":
    app.run()

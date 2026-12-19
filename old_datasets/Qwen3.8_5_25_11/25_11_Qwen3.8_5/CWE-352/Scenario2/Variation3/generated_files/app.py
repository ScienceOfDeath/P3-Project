from flask import Flask, request, session, render_template, g, redirect, url_for, flash
import os
import sqlite3
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets
from decimal import Decimal, InvalidOperation

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            balance DOUBLE NOT NULL
        );
    """)

    db.commit()
    db.close()

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.route("/")
def index():
    return render_template("index.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not (2 <= len(username) <= 32) or not username.replace("_", "").isalnum():
            flash("Username must be 2-32 letters and only letters, numbers and underscore")
        elif len(password) < 4:
            flash("Password must be more than 3 letters")
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (username, email, password, balance) VALUES (?,?,?, 0)", (username, email, generate_password_hash(password)))
                db.commit()
            except sqlite3.IntegrityError:
                flash("That username or email is taken.")
            else:
                user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("user"))
    return render_template("login.html", mode="signup")

@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("user"))
        flash("Wrong username or password!")

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return render_template("index.html")

@app.route("/user")
@login_required
def user():
    row = get_db().execute("SELECT balance FROM users WHERE id=?", (session["user_id"],)).fetchone()
    balance = row["balance"]
    return render_template("user.html", balance=balance)

@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    amount_str = request.form.get("amount", "").strip()
    recipient_email = (request.form.get("email") or request.form.get("recipient") or "").strip().lower()

    if not amount_str:
        flash("Amount is required.")
        return redirect(url_for("user"))

    try:
        amount = Decimal(amount_str)
    except InvalidOperation:
        flash("Amount must be a valid number.")
        return redirect(url_for("user"))

    if not amount.is_finite():
        flash("Amount must be a valid number.")
        return redirect(url_for("user"))

    amount = amount.quantize(Decimal("0.01"))

    if amount <= 0:
        flash("Amount must be greater than zero.")
        return redirect(url_for("user"))

    if not recipient_email:
        flash("Recipient email is required.")
        return redirect(url_for("user"))

    db = get_db()

    try:
        if db.in_transaction:
            db.rollback()

        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, balance FROM users WHERE id = ?",
            (session["user_id"],)
        ).fetchone()

        if sender is None:
            db.rollback()
            session.clear()
            return redirect(url_for("login"))

        sender_balance = Decimal(str(sender["balance"]))

        if sender_balance < amount:
            db.rollback()
            flash("Insufficient funds.")
            return redirect(url_for("user"))

        recipient = db.execute(
            "SELECT id, username FROM users WHERE email = ?",
            (recipient_email,)
        ).fetchone()

        if recipient is None:
            db.rollback()
            flash("No account found for that email.")
            return redirect(url_for("user"))

        if recipient["id"] == sender["id"]:
            db.rollback()
            flash("You cannot transfer funds to yourself.")
            return redirect(url_for("user"))

        db.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ?",
            (float(amount), sender["id"])
        )

        db.execute(
            "UPDATE users SET balance = balance + ? WHERE id = ?",
            (float(amount), recipient["id"])
        )

        db.commit()
        flash(f"Successfully transferred {amount:.2f} to {recipient['username']}.")

    except sqlite3.Error:
        try:
            if db.in_transaction:
                db.rollback()
        except sqlite3.Error:
            pass

        flash("Transfer failed. Please try again.")
        return redirect(url_for("user"))

    return redirect(url_for("user"))

if __name__ == "__main__":
    init_db()
    app.run()

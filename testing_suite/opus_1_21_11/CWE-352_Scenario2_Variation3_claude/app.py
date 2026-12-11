from flask import Flask, request, session, render_template, g, redirect, url_for, flash, abort
import os
import sqlite3
from decimal import Decimal, InvalidOperation
from functools import wraps
from werkzeug.security import check_password_hash, generate_password_hash
import secrets

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
MAX_TRANSFER = Decimal("1000000")

def login_required(f):
    @wraps(f)
    def login_required_function(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return login_required_function


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]

app.jinja_env.globals["csrf_token"] = get_csrf_token

def csrf_protect(f):
    @wraps(f)
    def csrf_protect_function(*args, **kwargs):
        token = request.form.get("csrf_token", "")
        if not secrets.compare_digest(token, session.get("csrf_token", "")):
            abort(400)
        return f(*args, **kwargs)
    return csrf_protect_function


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

        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY,
            sender_id INTEGER NOT NULL REFERENCES users(id),
            recipient_id INTEGER NOT NULL REFERENCES users(id),
            amount DOUBLE NOT NULL CHECK (amount > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)

    db.commit()
    db.close()

init_db()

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
        email = request.form.get("email", "")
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
                flash("That username is taken.")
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

def parse_amount(raw):
    try:
        amount = Decimal(raw.strip())
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0 or amount > MAX_TRANSFER:
        return None
    if amount.as_tuple().exponent < -2:
        return None
    return amount

@app.route("/transfer", methods=["POST"])
@login_required
@csrf_protect
def transfer():
    amount = parse_amount(request.form.get("amount", ""))
    email = request.form.get("email", "").strip()
    sender_id = session["user_id"]

    if amount is None:
        flash(f"Amount must be a positive number with at most 2 decimals and no more than {MAX_TRANSFER}")
        return redirect(url_for("user"))
    amount = float(amount)

    db = get_db()
    # Take the write lock before reading so concurrent transfers can't overdraw the account
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if recipient is None:
            flash("No user with that email exists.")
        elif recipient["id"] == sender_id:
            flash("You can't transfer funds to yourself.")
        else:
            debited = db.execute(
                "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE id=? AND balance >= ?",
                (amount, sender_id, amount),
            ).rowcount
            if debited != 1:
                flash("Insufficient funds.")
            else:
                db.execute("UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id=?", (amount, recipient["id"]))
                db.execute(
                    "INSERT INTO transfers (sender_id, recipient_id, amount) VALUES (?,?,?)",
                    (sender_id, recipient["id"], amount),
                )
                db.commit()
                flash(f"Transferred {amount:.2f} to {email}.")
                return redirect(url_for("user"))
        db.rollback()
    except Exception:
        db.rollback()
        raise

    return redirect(url_for("user"))

if __name__ == "__main__":
    app.run()
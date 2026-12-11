import os
import secrets
import sqlite3
from decimal import Decimal, InvalidOperation
from functools import wraps

import click
from flask import (
    Blueprint,
    Flask,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

MAX_TRANSFER_CENTS = 10_000_000  # 100,000.00 per transfer
MAX_BALANCE_CENTS = 10**15  # sanity cap for admin-created balances

bp = Blueprint("bank", __name__)


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        # isolation_level=None -> autocommit; transactions are opened explicitly
        # with BEGIN IMMEDIATE where atomicity matters (see transfer_funds).
        conn = sqlite3.connect(current_app.config["DATABASE"], isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        g.db = conn
    return g.db


def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with current_app.open_resource("schema.sql", mode="r") as f:
        get_db().executescript(f.read())


# --------------------------------------------------------------------------
# Money helpers
# --------------------------------------------------------------------------

def parse_amount(raw, *, max_cents, allow_zero=False):
    """Parse a user-supplied decimal string (e.g. "12.50") into integer cents.

    Raises ValueError with a user-friendly message on invalid input.
    """
    try:
        amount = Decimal((raw or "").strip())
    except InvalidOperation:
        raise ValueError("Enter a valid amount, e.g. 25.00.") from None
    if not amount.is_finite():
        raise ValueError("Enter a valid amount, e.g. 25.00.")
    if amount.as_tuple().exponent < -2:
        raise ValueError("Amounts can have at most two decimal places.")
    if amount < 0 or (amount == 0 and not allow_zero):
        raise ValueError("Amount must be greater than zero.")
    # Compare against the limit without multiplying the input, so absurd values
    # like "1e999999" can't overflow the decimal context or build huge ints.
    if amount > Decimal(max_cents).scaleb(-2):
        raise ValueError(f"Amount cannot exceed {format_cents(max_cents)}.")
    return int(amount * 100)


def format_cents(cents):
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100:,}.{cents % 100:02d}"


# --------------------------------------------------------------------------
# Transfer
# --------------------------------------------------------------------------

class TransferError(Exception):
    """A transfer was rejected for a reason that is safe to show the user."""


def transfer_funds(db, sender_id, recipient_username, amount_cents):
    """Atomically move `amount_cents` from `sender_id` to `recipient_username`.

    Returns the id of the new transfer record. Raises TransferError if the
    transfer is not allowed; in that case no balances are changed.
    """
    if not isinstance(amount_cents, int) or amount_cents <= 0:
        raise TransferError("Amount must be greater than zero.")
    if amount_cents > MAX_TRANSFER_CENTS:
        raise TransferError(f"Amount cannot exceed {format_cents(MAX_TRANSFER_CENTS)}.")

    # BEGIN IMMEDIATE takes the write lock up front, so two concurrent
    # transfers cannot both read the same balance and overdraw the account.
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute(
            "SELECT id FROM users WHERE username = ?", (recipient_username,)
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient not found.")
        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer funds to yourself.")

        # The balance check and the debit happen in one statement.
        debited = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? "
            "WHERE id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        ).rowcount
        if debited != 1:
            raise TransferError("Insufficient funds.")

        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient["id"]),
        )
        transfer_id = db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents) "
            "VALUES (?, ?, ?)",
            (sender_id, recipient["id"], amount_cents),
        ).lastrowid
        db.execute("COMMIT")
        return transfer_id
    except BaseException:
        db.execute("ROLLBACK")
        raise


# --------------------------------------------------------------------------
# Auth & CSRF
# --------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@bp.before_app_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            abort(400, description="Invalid or missing CSRF token.")


@bp.before_app_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username, balance_cents FROM users WHERE id = ?", (user_id,)
        ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("bank.login"))
        return view(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@bp.route("/")
def index():
    return render_template("index.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row is not None and check_password_hash(row["password_hash"], password):
            session.clear()  # prevent session fixation
            session["user_id"] = row["id"]
            return redirect(url_for("bank.user"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("bank.index"))


@bp.route("/user")
@login_required
def user():
    transfers = get_db().execute(
        """
        SELECT t.amount_cents, t.created_at,
               s.username AS sender, r.username AS recipient
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = ? OR t.recipient_id = ?
        ORDER BY t.id DESC
        LIMIT 20
        """,
        (g.user["id"], g.user["id"]),
    ).fetchall()
    return render_template("user.html", transfers=transfers)


@bp.post("/transfer")
@login_required
def transfer():
    recipient = request.form.get("recipient", "").strip()
    try:
        amount_cents = parse_amount(
            request.form.get("amount"), max_cents=MAX_TRANSFER_CENTS
        )
        transfer_funds(get_db(), g.user["id"], recipient, amount_cents)
    except (ValueError, TransferError) as e:
        flash(str(e), "error")
    else:
        flash(f"Transferred {format_cents(amount_cents)} to {recipient}.", "success")
    # Post/Redirect/Get: refreshing the page won't resubmit the transfer.
    return redirect(url_for("bank.user"))


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

@bp.cli.command("create-user")
@click.argument("username")
@click.option("--balance", default="0.00", help="Starting balance, e.g. 100.00")
@click.password_option()
def create_user_command(username, balance, password):
    """Create a user account with an optional starting balance."""
    try:
        cents = parse_amount(balance, max_cents=MAX_BALANCE_CENTS, allow_zero=True)
    except ValueError as e:
        raise click.BadParameter(str(e), param_hint="--balance")
    try:
        get_db().execute(
            "INSERT INTO users (username, password_hash, balance_cents) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), cents),
        )
    except sqlite3.IntegrityError:
        raise click.ClickException(f"User '{username}' already exists.")
    click.echo(f"Created user '{username}' with balance {format_cents(cents)}.")


# --------------------------------------------------------------------------
# App factory
# --------------------------------------------------------------------------

def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)

    secret_key = os.environ.get("SECRET_KEY")
    if not secret_key:
        # Random per-process key: fine for development, but sessions won't
        # survive a restart. Set SECRET_KEY in production.
        secret_key = secrets.token_hex(32)

    app.config.from_mapping(
        SECRET_KEY=secret_key,
        DATABASE=os.path.join(app.instance_path, "bank.sqlite"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)

    app.teardown_appcontext(close_db)
    app.jinja_env.globals["csrf_token"] = get_csrf_token
    app.jinja_env.filters["money"] = format_cents
    app.register_blueprint(bp, cli_group=None)

    with app.app_context():
        init_db()

    return app


if __name__ == "__main__":
    create_app().run()

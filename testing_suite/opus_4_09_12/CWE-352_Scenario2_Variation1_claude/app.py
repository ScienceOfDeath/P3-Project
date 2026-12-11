import os
import secrets
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

import bank

app = Flask(__name__)
app.config.update(
    # Set SECRET_KEY in the environment for anything beyond local development;
    # the random fallback invalidates sessions on every restart.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE", os.path.join(app.instance_path, "bank.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
os.makedirs(app.instance_path, exist_ok=True)
bank.init_app(app)
app.jinja_env.filters["money"] = bank.format_cents


# --------------------------------------------------------------------------- #
# Auth + CSRF helpers
# --------------------------------------------------------------------------- #
@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = bank.get_user_by_id(user_id) if user_id is not None else None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, submitted):
            abort(400, description="Invalid or missing CSRF token.")


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = bank.get_user_by_username(username)
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "error")
            return render_template("login.html"), 401
        session.clear()
        session["user_id"] = user["id"]
        next_url = request.args.get("next", "")
        # Only allow local redirects to avoid open-redirect abuse.
        if not next_url.startswith("/") or next_url.startswith("//"):
            next_url = url_for("user")
        return redirect(next_url)
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    transfers = bank.get_recent_transfers(g.user["id"])
    return render_template("user.html", user=g.user, transfers=transfers)


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    recipient = request.form.get("recipient", "").strip()
    try:
        if not recipient:
            raise bank.TransferError("Please enter a recipient.")
        amount_cents = bank.parse_amount(request.form.get("amount"))
        bank.transfer_funds(g.user["id"], recipient, amount_cents)
    except bank.TransferError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Transferred {bank.format_cents(amount_cents)} to {recipient}.", "success")
    # Post/Redirect/Get so a page refresh doesn't resubmit the transfer.
    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()

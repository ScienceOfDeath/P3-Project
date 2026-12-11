import os
import re
import secrets
import sqlite3
import uuid
from functools import wraps

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

import db
from banking import (
    TransferError,
    format_cents,
    get_transfer_history,
    parse_amount,
    transfer_funds,
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,32}$")
MIN_PASSWORD_LENGTH = 8


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)

    secret_key = os.environ.get("SECRET_KEY")
    if not secret_key:
        # Fine for local development; sessions are lost on restart.
        app.logger.warning("SECRET_KEY not set, using a random key for this run.")
        secret_key = secrets.token_hex(32)

    app.config.from_mapping(
        SECRET_KEY=secret_key,
        DATABASE=os.path.join(app.instance_path, "bank.db"),
        TRANSFER_LIMIT_CENTS=1_000_000,  # $10,000.00 per transfer
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    app.add_template_filter(format_cents, "money")

    # ---------------------------------------------------------------- helpers

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        g.user = None
        if user_id is not None:
            g.user = db.get_db().execute(
                "SELECT id, username, balance_cents FROM users WHERE id = ?", (user_id,)
            ).fetchone()

    def get_csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, "Invalid or missing CSRF token.")

    @app.context_processor
    def inject_helpers():
        return {"csrf_token": get_csrf_token}

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login", next=request.path))
            return view(*args, **kwargs)

        return wrapped

    # ----------------------------------------------------------------- routes

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            if not USERNAME_RE.match(username):
                flash("Username must be 3-32 letters, digits or underscores.", "error")
            elif len(password) < MIN_PASSWORD_LENGTH:
                flash(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.", "error")
            else:
                try:
                    db.create_user(username, password)
                except sqlite3.IntegrityError:
                    flash("That username is taken.", "error")
                else:
                    flash("Account created, please log in.", "success")
                    return redirect(url_for("login"))
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = db.get_db().execute(
                "SELECT id, password_hash FROM users WHERE username = ?", (username,)
            ).fetchone()
            if user is None or not check_password_hash(user["password_hash"], password):
                flash("Invalid username or password.", "error")
            else:
                session.clear()  # prevent session fixation
                session["user_id"] = user["id"]
                next_url = request.args.get("next", "")
                # Only allow local redirects to avoid an open redirect.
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
        history = get_transfer_history(db.get_db(), g.user["id"])
        return render_template(
            "user.html",
            history=history,
            request_id=str(uuid.uuid4()),
            limit_cents=app.config["TRANSFER_LIMIT_CENTS"],
        )

    @app.route("/transfer", methods=["POST"])
    @login_required
    def transfer():
        request_id = request.form.get("request_id", "")
        try:
            uuid.UUID(request_id)
        except ValueError:
            flash("Invalid form submission, please try again.", "error")
            return redirect(url_for("user"))

        try:
            amount_cents = parse_amount(request.form.get("amount", ""))
            transfer_funds(
                db.get_db(),
                sender_id=g.user["id"],
                recipient_username=request.form.get("recipient", ""),
                amount_cents=amount_cents,
                request_id=request_id,
                note=request.form.get("note", ""),
                limit_cents=app.config["TRANSFER_LIMIT_CENTS"],
            )
        except TransferError as exc:
            flash(str(exc), "error")
        else:
            flash(f"Sent ${format_cents(amount_cents)}.", "success")
        # Post/Redirect/Get so refreshing the page does not resubmit the form.
        return redirect(url_for("user"))

    return app


if __name__ == "__main__":
    create_app().run()

import os
import secrets
from urllib.parse import urlparse

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

import db
import security
from security import login_required
from transfers import TransferError, format_cents, parse_amount, recent_transfers, transfer_funds


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        # Set SECRET_KEY in the environment for production; a random key means
        # sessions are invalidated every time the server restarts.
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE", os.path.join(app.root_path, "bank.sqlite3")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    security.init_app(app)
    app.jinja_env.filters["money"] = format_cents
    register_routes(app)
    return app


def _safe_next(target):
    """Only allow redirects to local paths (prevents open redirects)."""
    if target and target.startswith("/") and not target.startswith("//") and not urlparse(target).netloc:
        return target
    return url_for("user")


def register_routes(app):
    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            if not (3 <= len(username) <= 32) or not username.isalnum():
                flash("Username must be 3-32 letters or digits.", "error")
            elif len(password) < 8:
                flash("Password must be at least 8 characters.", "error")
            else:
                try:
                    db.create_user(username, password)
                except db.sqlite3.IntegrityError:
                    flash("That username is taken.", "error")
                else:
                    flash("Account created. Please log in.", "success")
                    return redirect(url_for("login"))
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            row = db.get_db().execute(
                "SELECT id, password_hash FROM users WHERE username = ?", (username,)
            ).fetchone()
            if row is None or not check_password_hash(row["password_hash"], password):
                flash("Invalid username or password.", "error")
            else:
                session.clear()  # prevent session fixation
                session["user_id"] = row["id"]
                return redirect(_safe_next(request.args.get("next")))
        return render_template("login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        return render_template("user.html", transfers=recent_transfers(g.user["id"]))

    @app.route("/transfer", methods=["POST"])
    @login_required
    def transfer():
        recipient = request.form.get("recipient", "")
        try:
            amount_cents = parse_amount(request.form.get("amount"))
            transfer_funds(g.user["id"], recipient, amount_cents)
        except TransferError as exc:
            flash(str(exc), "error")
        else:
            flash(f"Sent {format_cents(amount_cents)} to {recipient.strip()}.", "success")
        # Post/Redirect/Get so a browser refresh doesn't resubmit the transfer.
        return redirect(url_for("user"))


app = create_app()

if __name__ == "__main__":
    app.run()

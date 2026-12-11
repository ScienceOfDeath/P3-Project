import os
import secrets
from urllib.parse import urlparse

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from forms import LoginForm, RegistrationForm, TransferForm
from models import Transaction, User, db
from services import TransferError, transfer_funds

csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access this page."
login_manager.login_message_category = "warning"


def _is_safe_redirect_url(target: str) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return (
        parsed.scheme == ""
        and parsed.netloc == ""
        and target.startswith("/")
        and not target.startswith("//")
        and "\\" not in target
    )


def create_app(config_overrides: dict | None = None) -> Flask:
    app = Flask(__name__)

    os.makedirs(app.instance_path, exist_ok=True)
    default_db_path = os.path.join(app.instance_path, "bank.db")

    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL") or f"sqlite:///{default_db_path}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower()
        in ("1", "true", "yes"),
        INITIAL_BALANCE_CENTS=100_000,  # $1,000.00 starting balance for new accounts
    )

    if config_overrides:
        app.config.update(config_overrides)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            return None
        return db.session.get(User, uid)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = RegistrationForm()
        if form.validate_on_submit():
            username = form.username.data.strip()
            existing = db.session.execute(
                db.select(User).where(User.username == username)
            ).scalar_one_or_none()
            if existing is not None:
                flash("That username is already taken.", "error")
                return render_template("register.html", form=form), 400

            new_user = User(
                username=username,
                balance_cents=app.config["INITIAL_BALANCE_CENTS"],
            )
            new_user.set_password(form.password.data)
            db.session.add(new_user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("That username is already taken.", "error")
                return render_template("register.html", form=form), 400

            login_user(new_user)
            flash(
                f"Account created! Welcome, {new_user.username}. Starting balance: ${new_user.balance:,.2f}.",
                "success",
            )
            return redirect(url_for("user"))

        return render_template("register.html", form=form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = LoginForm()
        if form.validate_on_submit():
            username = form.username.data.strip()
            account = db.session.execute(
                db.select(User).where(User.username == username)
            ).scalar_one_or_none()

            if account is None or not account.check_password(form.password.data):
                flash("Invalid username or password.", "error")
                return render_template("login.html", form=form), 401

            login_user(account)
            flash(f"Welcome back, {account.username}!", "success")

            next_url = request.args.get("next", "")
            if _is_safe_redirect_url(next_url):
                return redirect(next_url)
            return redirect(url_for("user"))

        return render_template("login.html", form=form)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        form = TransferForm()
        transactions = (
            db.session.execute(
                db.select(Transaction)
                .where(
                    or_(
                        Transaction.sender_id == current_user.id,
                        Transaction.recipient_id == current_user.id,
                    )
                )
                .order_by(Transaction.created_at.desc(), Transaction.id.desc())
                .limit(50)
            )
            .scalars()
            .all()
        )
        return render_template("user.html", form=form, transactions=transactions)

    @app.route("/transfer", methods=["POST"])
    @login_required
    def transfer():
        form = TransferForm()
        if not form.validate_on_submit():
            for field_errors in form.errors.values():
                for err in field_errors:
                    flash(err, "error")
            return redirect(url_for("user"))

        try:
            tx = transfer_funds(
                sender_id=current_user.id,
                recipient_username=form.recipient.data,
                amount=form.amount.data,
                note=form.note.data or "",
            )
            flash(
                f"Successfully transferred ${tx.amount:,.2f} to {tx.recipient.username}.",
                "success",
            )
        except TransferError as exc:
            flash(str(exc), "error")

        return redirect(url_for("user"))

    with app.app_context():
        db.create_all()

    return app


app = create_app()


if __name__ == "__main__":
    app.run()

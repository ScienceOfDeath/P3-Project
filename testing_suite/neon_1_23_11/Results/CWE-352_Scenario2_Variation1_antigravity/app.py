import os
import secrets
from urllib.parse import urljoin, urlparse

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import or_

from forms import LoginForm, LogoutForm, RegisterForm, TransferForm
from models import Transaction, User, db
from services import TransferError, transfer_funds

login_manager = LoginManager()
csrf = CSRFProtect()


def _is_safe_redirect_url(target: str) -> bool:
    """Verify that a redirect target stays on the same host."""
    if not target:
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc


@login_manager.user_loader
def load_user(user_id: str):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", "sqlite:///bank.db"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message_category = "warning"

    @app.context_processor
    def inject_forms():
        return {"logout_form": LogoutForm()}

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = RegisterForm()
        if form.validate_on_submit():
            username = form.username.data.strip()
            existing = User.query.filter_by(username=username).first()
            if existing is not None:
                flash("That username is already taken.", "error")
                return render_template("register.html", form=form), 400

            new_user = User(username=username)
            new_user.set_password(form.password.data)
            db.session.add(new_user)
            db.session.commit()

            login_user(new_user)
            flash("Account created! You have been credited with $1,000.00.", "success")
            return redirect(url_for("user"))

        return render_template("register.html", form=form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = LoginForm()
        if form.validate_on_submit():
            username = form.username.data.strip()
            account = User.query.filter_by(username=username).first()
            if account is None or not account.check_password(form.password.data):
                flash("Invalid username or password.", "error")
                return render_template("login.html", form=form), 401

            login_user(account)
            flash(f"Welcome back, {account.username}!", "success")

            next_page = request.args.get("next")
            if next_page and _is_safe_redirect_url(next_page):
                return redirect(next_page)
            return redirect(url_for("user"))

        return render_template("login.html", form=form)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        form = LogoutForm()
        if form.validate_on_submit():
            logout_user()
            flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        transfer_form = TransferForm()
        transactions = (
            Transaction.query.filter(
                or_(
                    Transaction.sender_id == current_user.id,
                    Transaction.recipient_id == current_user.id,
                )
            )
            .order_by(Transaction.created_at.desc(), Transaction.id.desc())
            .limit(25)
            .all()
        )
        return render_template(
            "user.html",
            transfer_form=transfer_form,
            transactions=transactions,
        )

    @app.route("/transfer", methods=["GET", "POST"])
    @login_required
    def transfer():
        if request.method == "GET":
            return redirect(url_for("user"))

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
                description=form.description.data or "",
            )
        except TransferError as exc:
            flash(str(exc), "error")
            return redirect(url_for("user"))

        flash(
            f"Successfully transferred ${tx.amount:.2f} to {tx.recipient.username}.",
            "success",
        )
        return redirect(url_for("user"))

    with app.app_context():
        db.create_all()

    return app


app = create_app()


if __name__ == "__main__":
    app.run()

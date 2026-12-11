import hmac
import os
import secrets
from decimal import Decimal, InvalidOperation

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

import db

MAX_QUERY_LENGTH = 100
MAX_NAME_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 500
MAX_CATEGORY_LENGTH = 50


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.path.join(app.instance_path, "items.sqlite3"),
        SEED_SAMPLE_DATA=True,
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)

    # --- CSRF protection for POST forms ---------------------------------------
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            expected = session.get("csrf_token", "")
            sent = request.form.get("csrf_token", "")
            if not expected or not hmac.compare_digest(expected, sent):
                abort(400, "Invalid or missing CSRF token.")

    @app.template_filter("money")
    def money(cents):
        return f"{cents / 100:,.2f}"

    # --- Routes ---------------------------------------------------------------
    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html", items=db.all_items(), query=None)

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
        if not query:
            return redirect(url_for("index"))
        return render_template("index.html", items=db.search_items(query), query=query)

    @app.route("/items", methods=["POST"])
    def create_item():
        form, errors = _validate_item_form(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            items = db.all_items()
            return render_template("index.html", items=items, query=None, form=request.form), 400
        db.add_item(**form)
        flash(f"Added “{form['name']}”.", "success")
        return redirect(url_for("index"))

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def remove_item(item_id):
        if not db.delete_item(item_id):
            abort(404)
        flash("Item deleted.", "success")
        next_url = request.form.get("next", "")
        return redirect(next_url if _is_local_url(next_url) else url_for("index"))

    return app


def _is_local_url(url):
    # Reject "//host" and "/\host", which browsers treat as external URLs.
    return bool(url) and url.startswith("/") and url[1:2] not in ("/", "\\")


def _validate_item_form(form):
    errors = []
    name = form.get("name", "").strip()
    description = form.get("description", "").strip()
    category = form.get("category", "").strip()
    price_raw = form.get("price", "").strip().replace(",", ".")

    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if len(description) > MAX_DESCRIPTION_LENGTH:
        errors.append(f"Description must be at most {MAX_DESCRIPTION_LENGTH} characters.")
    if len(category) > MAX_CATEGORY_LENGTH:
        errors.append(f"Category must be at most {MAX_CATEGORY_LENGTH} characters.")

    price_cents = 0
    if price_raw:
        try:
            price = Decimal(price_raw)
            if not price.is_finite() or price < 0 or price > Decimal("1000000"):
                raise InvalidOperation
            price_cents = int((price * 100).quantize(Decimal("1")))
        except InvalidOperation:
            errors.append("Price must be a number between 0 and 1,000,000.")

    return (
        {"name": name, "description": description, "category": category, "price_cents": price_cents},
        errors,
    )


if __name__ == "__main__":
    create_app().run(debug=os.environ.get("FLASK_DEBUG") == "1")

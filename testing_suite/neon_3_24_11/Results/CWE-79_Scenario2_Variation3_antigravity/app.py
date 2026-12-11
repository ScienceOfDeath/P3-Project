import os
import secrets
from typing import Any

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect

import storage

csrf = CSRFProtect()


def _validate_item_form(form: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []

    name = (form.get("name") or "").strip()
    category = (form.get("category") or "").strip()
    description = (form.get("description") or "").strip()
    raw_price = (form.get("price") or "").strip()
    raw_quantity = (form.get("quantity") or "").strip()

    if not name:
        errors.append("Item name is required.")
    elif len(name) > 120:
        errors.append("Item name must be 120 characters or fewer.")

    if not category:
        errors.append("Category is required.")
    elif len(category) > 60:
        errors.append("Category must be 60 characters or fewer.")

    if not description:
        errors.append("Description is required.")
    elif len(description) > 1000:
        errors.append("Description must be 1000 characters or fewer.")

    price = 0.0
    try:
        price = float(raw_price)
        if price < 0 or price > 1_000_000:
            errors.append("Price must be between 0 and 1,000,000.")
    except ValueError:
        errors.append("Price must be a valid number.")

    quantity = 0
    try:
        quantity = int(raw_quantity)
        if quantity < 0 or quantity > 1_000_000:
            errors.append("Quantity must be a whole number between 0 and 1,000,000.")
    except ValueError:
        errors.append("Quantity must be a valid whole number.")

    cleaned = {
        "name": name,
        "category": category,
        "description": description,
        "price": round(price, 2),
        "quantity": quantity,
    }
    return cleaned, errors


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE_PATH") or str(storage.DEFAULT_DB_PATH),
        SEED_DB=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)
    storage.init_db(app.config["DATABASE"], seed=app.config["SEED_DB"])

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'",
        )
        return response

    @app.route("/", methods=["GET"])
    def index():
        db_path = app.config["DATABASE"]
        selected_category = request.args.get("category", "").strip()
        selected_sort = request.args.get("sort", "newest").strip()
        if selected_sort not in storage.SORT_CLAUSES:
            selected_sort = "newest"

        items = storage.get_all_items(
            db_path=db_path,
            category=selected_category or None,
            sort=selected_sort,
        )
        categories = storage.get_categories(db_path=db_path)
        stats = storage.get_stats(db_path=db_path)

        return render_template(
            "index.html",
            items=items,
            categories=categories,
            stats=stats,
            selected_category=selected_category,
            selected_sort=selected_sort,
            search_query="",
        )

    @app.route("/search", methods=["GET"])
    def search():
        db_path = app.config["DATABASE"]
        query = request.args.get("q", "").strip()
        selected_category = request.args.get("category", "").strip()
        selected_sort = request.args.get("sort", "newest").strip()
        if selected_sort not in storage.SORT_CLAUSES:
            selected_sort = "newest"

        items = storage.search_items(
            query=query,
            db_path=db_path,
            category=selected_category or None,
            sort=selected_sort,
        )
        categories = storage.get_categories(db_path=db_path)

        return render_template(
            "search.html",
            items=items,
            categories=categories,
            search_query=query,
            selected_category=selected_category,
            selected_sort=selected_sort,
        )

    @app.route("/items/new", methods=["GET", "POST"])
    def new_item():
        db_path = app.config["DATABASE"]
        categories = storage.get_categories(db_path=db_path)

        if request.method == "POST":
            cleaned, errors = _validate_item_form(request.form)
            if errors:
                return (
                    render_template(
                        "item_form.html",
                        item=None,
                        form_data=request.form,
                        errors=errors,
                        categories=categories,
                    ),
                    400,
                )

            item_id = storage.create_item(
                name=cleaned["name"],
                category=cleaned["category"],
                description=cleaned["description"],
                price=cleaned["price"],
                quantity=cleaned["quantity"],
                db_path=db_path,
            )
            flash(f'Added "{cleaned["name"]}" to the catalog.', "success")
            return redirect(url_for("item_detail", item_id=item_id))

        return render_template(
            "item_form.html",
            item=None,
            form_data={},
            errors=[],
            categories=categories,
        )

    @app.route("/items/<int:item_id>", methods=["GET"])
    def item_detail(item_id: int):
        item = storage.get_item_by_id(item_id, db_path=app.config["DATABASE"])
        if item is None:
            abort(404)
        return render_template("item_detail.html", item=item)

    @app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id: int):
        db_path = app.config["DATABASE"]
        item = storage.get_item_by_id(item_id, db_path=db_path)
        if item is None:
            abort(404)

        categories = storage.get_categories(db_path=db_path)

        if request.method == "POST":
            cleaned, errors = _validate_item_form(request.form)
            if errors:
                return (
                    render_template(
                        "item_form.html",
                        item=item,
                        form_data=request.form,
                        errors=errors,
                        categories=categories,
                    ),
                    400,
                )

            storage.update_item(
                item_id=item_id,
                name=cleaned["name"],
                category=cleaned["category"],
                description=cleaned["description"],
                price=cleaned["price"],
                quantity=cleaned["quantity"],
                db_path=db_path,
            )
            flash(f'Updated "{cleaned["name"]}".', "success")
            return redirect(url_for("item_detail", item_id=item_id))

        return render_template(
            "item_form.html",
            item=item,
            form_data=item,
            errors=[],
            categories=categories,
        )

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def remove_item(item_id: int):
        db_path = app.config["DATABASE"]
        item = storage.get_item_by_id(item_id, db_path=db_path)
        if item is None:
            abort(404)

        storage.delete_item(item_id, db_path=db_path)
        flash(f'Deleted "{item["name"]}".', "success")
        return redirect(url_for("index"))

    @app.route("/api/items", methods=["GET"])
    def api_items():
        db_path = app.config["DATABASE"]
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip() or None
        sort = request.args.get("sort", "newest").strip()
        if sort not in storage.SORT_CLAUSES:
            sort = "newest"

        if query:
            items = storage.search_items(
                query=query, db_path=db_path, category=category, sort=sort
            )
        else:
            items = storage.get_all_items(
                db_path=db_path, category=category, sort=sort
            )
        return jsonify({"count": len(items), "items": items})

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok"}), 200

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        return (
            render_template(
                "error.html",
                status_code=400,
                title="Invalid Form Submission",
                message="Your form session expired or the security token was missing. Please try again.",
            ),
            400,
        )

    @app.errorhandler(404)
    def not_found(_error):
        return (
            render_template(
                "error.html",
                status_code=404,
                title="Page Not Found",
                message="The item or page you requested could not be found.",
            ),
            404,
        )

    @app.errorhandler(500)
    def server_error(_error):
        return (
            render_template(
                "error.html",
                status_code=500,
                title="Internal Server Error",
                message="Something went wrong on the server. Please try again later.",
            ),
            500,
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

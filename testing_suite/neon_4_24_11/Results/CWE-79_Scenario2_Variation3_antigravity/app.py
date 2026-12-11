"""Flask web application for storing, browsing, and searching items."""

from __future__ import annotations

import os
import secrets
from typing import Any

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from storage import DEFAULT_DB_PATH, ItemStorage


def _parse_item_form(form: Any) -> tuple[dict[str, Any], list[str]]:
    """Parse and validate item form inputs, returning cleaned data and error messages."""
    errors: list[str] = []
    name = (form.get("name") or "").strip()
    category = (form.get("category") or "").strip() or "General"
    description = (form.get("description") or "").strip()
    raw_quantity = (form.get("quantity") or "").strip()
    raw_price = (form.get("price") or "").strip()

    if not name:
        errors.append("Item name is required.")
    elif len(name) > 120:
        errors.append("Item name must be 120 characters or fewer.")

    if len(category) > 60:
        errors.append("Category must be 60 characters or fewer.")

    if len(description) > 1000:
        errors.append("Description must be 1000 characters or fewer.")

    quantity = 0
    try:
        quantity = int(raw_quantity)
        if quantity < 0:
            errors.append("Quantity cannot be negative.")
    except ValueError:
        errors.append("Quantity must be a whole number.")

    price = 0.0
    try:
        price = round(float(raw_price), 2)
        if price < 0:
            errors.append("Price cannot be negative.")
    except ValueError:
        errors.append("Price must be a valid number.")

    cleaned = {
        "name": name,
        "category": category,
        "description": description,
        "quantity": quantity,
        "price": price,
    }
    return cleaned, errors


def create_app(
    db_path: str | None = None,
    seed_if_empty: bool = True,
    testing: bool = False,
) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
    app.config["TESTING"] = testing
    app.config["WTF_CSRF_ENABLED"] = not testing

    resolved_db_path = db_path or os.environ.get("ITEMS_DB_PATH") or DEFAULT_DB_PATH
    storage = ItemStorage(resolved_db_path)
    storage.init_db(seed_if_empty=seed_if_empty)
    app.extensions["storage"] = storage

    def get_csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_hex(32)
            session["_csrf_token"] = token
        return token

    def validate_csrf() -> None:
        if not app.config.get("WTF_CSRF_ENABLED", True):
            return
        expected = session.get("_csrf_token")
        provided = request.form.get("csrf_token")
        if not expected or not provided or not secrets.compare_digest(expected, provided):
            abort(400, description="Invalid or missing CSRF token.")

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {"csrf_token": get_csrf_token}

    @app.route("/", methods=["GET"])
    def index():
        category = (request.args.get("category") or "").strip()
        sort_by = (request.args.get("sort") or "created_at").strip()
        sort_dir = (request.args.get("dir") or "DESC").strip()

        items = storage.get_all_items(
            category=category or None,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        categories = storage.get_categories()
        stats = storage.get_stats()

        return render_template(
            "index.html",
            items=items,
            categories=categories,
            stats=stats,
            active_category=category,
            query="",
            sort_by=sort_by,
            sort_dir=sort_dir,
            is_search=False,
        )

    @app.route("/search", methods=["GET"])
    def search():
        query = (request.args.get("q") or "").strip()
        category = (request.args.get("category") or "").strip()
        items = storage.search_items(query=query, category=category or None)

        if request.args.get("format") == "json" or (
            request.accept_mimetypes.best == "application/json"
            and not request.accept_mimetypes.accept_html
        ):
            return jsonify({"query": query, "category": category, "count": len(items), "items": items})

        categories = storage.get_categories()
        stats = storage.get_stats()

        return render_template(
            "index.html",
            items=items,
            categories=categories,
            stats=stats,
            active_category=category,
            query=query,
            sort_by="name",
            sort_dir="ASC",
            is_search=True,
        )

    @app.route("/items/new", methods=["GET", "POST"])
    def create_item():
        categories = storage.get_categories()
        if request.method == "POST":
            validate_csrf()
            cleaned, errors = _parse_item_form(request.form)
            if errors:
                for err in errors:
                    flash(err, "error")
                return (
                    render_template(
                        "item_form.html",
                        item=request.form,
                        categories=categories,
                        mode="create",
                    ),
                    400,
                )
            item_id = storage.add_item(**cleaned)
            flash(f"Added '{cleaned['name']}' to inventory.", "success")
            return redirect(url_for("item_detail", item_id=item_id))

        return render_template(
            "item_form.html",
            item={"name": "", "category": "", "description": "", "quantity": 1, "price": "0.00"},
            categories=categories,
            mode="create",
        )

    @app.route("/items/<int:item_id>", methods=["GET"])
    def item_detail(item_id: int):
        item = storage.get_item(item_id)
        if item is None:
            abort(404, description="Item not found.")
        return render_template("item_detail.html", item=item)

    @app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id: int):
        existing = storage.get_item(item_id)
        if existing is None:
            abort(404, description="Item not found.")

        categories = storage.get_categories()
        if request.method == "POST":
            validate_csrf()
            cleaned, errors = _parse_item_form(request.form)
            if errors:
                for err in errors:
                    flash(err, "error")
                form_data = dict(request.form)
                form_data["id"] = item_id
                return (
                    render_template(
                        "item_form.html",
                        item=form_data,
                        categories=categories,
                        mode="edit",
                    ),
                    400,
                )
            storage.update_item(item_id, **cleaned)
            flash(f"Updated '{cleaned['name']}'.", "success")
            return redirect(url_for("item_detail", item_id=item_id))

        return render_template(
            "item_form.html",
            item=existing,
            categories=categories,
            mode="edit",
        )

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def delete_item(item_id: int):
        validate_csrf()
        existing = storage.get_item(item_id)
        if existing is None:
            abort(404, description="Item not found.")
        storage.delete_item(item_id)
        flash(f"Deleted '{existing['name']}'.", "success")
        return redirect(url_for("index"))

    @app.route("/api/items", methods=["GET"])
    def api_items():
        category = (request.args.get("category") or "").strip() or None
        items = storage.get_all_items(category=category)
        return jsonify({"count": len(items), "items": items})

    @app.route("/api/search", methods=["GET"])
    def api_search():
        query = (request.args.get("q") or "").strip()
        category = (request.args.get("category") or "").strip() or None
        items = storage.search_items(query=query, category=category)
        return jsonify({"query": query, "category": category or "", "count": len(items), "items": items})

    @app.route("/health", methods=["GET"])
    def health():
        stats = storage.get_stats()
        return jsonify({"status": "ok", "item_count": stats["item_count"]})

    @app.errorhandler(400)
    def bad_request(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": str(error.description)}), 400
        return render_template("error.html", code=400, title="Bad Request", message=error.description), 400

    @app.errorhandler(404)
    def not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Not found"}), 404
        return render_template("error.html", code=404, title="Page Not Found", message=error.description), 404

    @app.errorhandler(500)
    def internal_error(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Internal server error"}), 500
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="Something went wrong on our end. Please try again.",
            ),
            500,
        )

    return app


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=debug_mode)

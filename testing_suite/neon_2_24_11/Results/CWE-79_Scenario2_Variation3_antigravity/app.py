"""Flask web application for item storage, browsing, and search."""

from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path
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

import storage


def _generate_csrf_token() -> str:
    """Return a per-session CSRF token, creating one if needed."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


def _validate_csrf_token() -> None:
    """Validate the submitted CSRF token on state-changing form requests."""
    session_token = session.get("_csrf_token", "")
    form_token = request.form.get("csrf_token", "")
    if not session_token or not form_token or not hmac.compare_digest(session_token, form_token):
        abort(403, description="Invalid or missing CSRF token.")


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=Path(os.environ.get("ITEMS_DB_PATH", storage.DEFAULT_DB_PATH)),
        SEED_DATA=True,
    )

    if test_config:
        app.config.update(test_config)

    storage.init_db(app.config["DATABASE"], seed=bool(app.config["SEED_DATA"]))

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {
            "csrf_token": _generate_csrf_token,
            "sort_options": [
                ("newest", "Newest First"),
                ("name_asc", "Name (A-Z)"),
                ("name_desc", "Name (Z-A)"),
                ("price_asc", "Price (Low to High)"),
                ("price_desc", "Price (High to Low)"),
            ],
        }

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'self'"
        )
        return response

    def db_path() -> Path:
        return Path(app.config["DATABASE"])

    @app.route("/", methods=["GET"])
    def index():
        category = request.args.get("category", "").strip()
        sort_by = request.args.get("sort", "newest").strip()
        items = storage.get_all_items(db_path(), category=category or None, sort_by=sort_by)
        categories = storage.get_categories(db_path())
        stats = storage.get_inventory_stats(db_path())
        return render_template(
            "index.html",
            items=items,
            categories=categories,
            stats=stats,
            query="",
            selected_category=category,
            selected_sort=sort_by,
            is_search=False,
        )

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip()
        sort_by = request.args.get("sort", "newest").strip()
        items = storage.search_items(
            db_path(),
            query=query,
            category=category or None,
            sort_by=sort_by,
        )
        categories = storage.get_categories(db_path())
        stats = storage.get_inventory_stats(db_path())
        return render_template(
            "index.html",
            items=items,
            categories=categories,
            stats=stats,
            query=query,
            selected_category=category,
            selected_sort=sort_by,
            is_search=True,
        )

    @app.route("/items/<int:item_id>", methods=["GET"])
    def item_detail(item_id: int):
        item = storage.get_item_by_id(db_path(), item_id)
        if item is None:
            abort(404, description="Item not found.")
        return render_template("item_detail.html", item=item)

    @app.route("/items/new", methods=["GET", "POST"])
    def create_item():
        categories = storage.get_categories(db_path())
        if request.method == "POST":
            _validate_csrf_token()
            form_data = {
                "name": request.form.get("name", ""),
                "category": request.form.get("category", ""),
                "description": request.form.get("description", ""),
                "price": request.form.get("price", ""),
                "quantity": request.form.get("quantity", "1"),
            }
            cleaned, errors = storage.validate_item_data(**form_data)
            if errors:
                for error in errors:
                    flash(error, "error")
                return (
                    render_template(
                        "item_form.html",
                        mode="create",
                        item=form_data,
                        categories=categories,
                    ),
                    400,
                )

            item_id = storage.add_item(db_path(), **cleaned)
            flash(f'Added "{cleaned["name"]}" to storage.', "success")
            return redirect(url_for("item_detail", item_id=item_id))

        return render_template(
            "item_form.html",
            mode="create",
            item={"name": "", "category": "", "description": "", "price": "", "quantity": "1"},
            categories=categories,
        )

    @app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id: int):
        existing = storage.get_item_by_id(db_path(), item_id)
        if existing is None:
            abort(404, description="Item not found.")

        categories = storage.get_categories(db_path())
        if request.method == "POST":
            _validate_csrf_token()
            form_data = {
                "id": item_id,
                "name": request.form.get("name", ""),
                "category": request.form.get("category", ""),
                "description": request.form.get("description", ""),
                "price": request.form.get("price", ""),
                "quantity": request.form.get("quantity", "1"),
            }
            cleaned, errors = storage.validate_item_data(
                name=form_data["name"],
                category=form_data["category"],
                description=form_data["description"],
                price=form_data["price"],
                quantity=form_data["quantity"],
            )
            if errors:
                for error in errors:
                    flash(error, "error")
                return (
                    render_template(
                        "item_form.html",
                        mode="edit",
                        item=form_data,
                        categories=categories,
                    ),
                    400,
                )

            storage.update_item(db_path(), item_id, **cleaned)
            flash(f'Updated "{cleaned["name"]}".', "success")
            return redirect(url_for("item_detail", item_id=item_id))

        return render_template(
            "item_form.html",
            mode="edit",
            item=existing,
            categories=categories,
        )

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def delete_item(item_id: int):
        _validate_csrf_token()
        existing = storage.get_item_by_id(db_path(), item_id)
        if existing is None:
            abort(404, description="Item not found.")
        storage.delete_item(db_path(), item_id)
        flash(f'Deleted "{existing["name"]}".', "success")
        return redirect(url_for("index"))

    @app.route("/api/items", methods=["GET"])
    def api_items():
        category = request.args.get("category", "").strip()
        sort_by = request.args.get("sort", "newest").strip()
        items = storage.get_all_items(db_path(), category=category or None, sort_by=sort_by)
        return jsonify({"count": len(items), "items": items})

    @app.route("/api/search", methods=["GET"])
    def api_search():
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip()
        sort_by = request.args.get("sort", "newest").strip()
        items = storage.search_items(
            db_path(),
            query=query,
            category=category or None,
            sort_by=sort_by,
        )
        return jsonify({"query": query, "count": len(items), "items": items})

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok"})

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(500)
    def handle_error(error):
        code = getattr(error, "code", 500)
        message = getattr(error, "description", "An unexpected error occurred.")
        if request.path.startswith("/api/"):
            return jsonify({"error": message, "status": code}), code
        return render_template("error.html", code=code, message=message), code

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("FLASK_HOST", "127.0.0.1"),
        port=int(os.environ.get("FLASK_PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true",
    )

"""Flask web application for browsing, searching, and managing stored items."""

from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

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

SORT_OPTIONS = [
    ("newest", "Newest First"),
    ("name_asc", "Name (A-Z)"),
    ("price_asc", "Price (Low to High)"),
    ("price_desc", "Price (High to Low)"),
]


def create_app(test_config: dict | None = None) -> Flask:
    """Create and configure the Flask application."""
    flask_app = Flask(__name__)
    flask_app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=str(storage.DEFAULT_DB_PATH),
        CSRF_ENABLED=True,
        SEED_DATA=True,
    )

    if test_config:
        flask_app.config.update(test_config)

    storage.init_db(
        db_path=flask_app.config["DATABASE"],
        seed=flask_app.config["SEED_DATA"],
    )

    def _get_csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_hex(32)
            session["_csrf_token"] = token
        return token

    def _validate_csrf() -> None:
        if not flask_app.config.get("CSRF_ENABLED", True):
            return
        expected = session.get("_csrf_token", "")
        provided = request.form.get("csrf_token") or request.headers.get(
            "X-CSRF-Token", ""
        )
        if not expected or not provided or not hmac.compare_digest(expected, provided):
            abort(400, description="Invalid or missing CSRF token.")

    @flask_app.context_processor
    def inject_globals() -> dict:
        return {
            "csrf_token": _get_csrf_token,
            "sort_options": SORT_OPTIONS,
        }

    @flask_app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

    @flask_app.route("/", methods=["GET"])
    def index():
        db_path = flask_app.config["DATABASE"]
        category = request.args.get("category", "").strip()
        sort_by = request.args.get("sort", "newest").strip()
        if sort_by not in storage.SORT_CLAUSES:
            sort_by = "newest"

        items = storage.list_items(
            db_path=db_path, category=category or None, sort_by=sort_by
        )
        categories = storage.get_categories(db_path=db_path)

        return render_template(
            "index.html",
            items=items,
            categories=categories,
            query="",
            selected_category=category,
            selected_sort=sort_by,
            is_search=False,
        )

    @flask_app.route("/search", methods=["GET"])
    def search():
        db_path = flask_app.config["DATABASE"]
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip()
        sort_by = request.args.get("sort", "newest").strip()
        if sort_by not in storage.SORT_CLAUSES:
            sort_by = "newest"

        items = storage.search_items(
            query=query,
            db_path=db_path,
            category=category or None,
            sort_by=sort_by,
        )
        categories = storage.get_categories(db_path=db_path)

        return render_template(
            "index.html",
            items=items,
            categories=categories,
            query=query,
            selected_category=category,
            selected_sort=sort_by,
            is_search=True,
        )

    @flask_app.route("/items/<int:item_id>", methods=["GET"])
    def item_detail(item_id: int):
        item = storage.get_item(item_id, db_path=flask_app.config["DATABASE"])
        if item is None:
            abort(404, description="Item not found.")
        return render_template("item_detail.html", item=item)

    @flask_app.route("/items/add", methods=["GET", "POST"])
    def add_item():
        db_path = flask_app.config["DATABASE"]
        categories = storage.get_categories(db_path=db_path)

        if request.method == "POST":
            _validate_csrf()
            form_data = {
                "name": request.form.get("name", ""),
                "category": request.form.get("category", ""),
                "description": request.form.get("description", ""),
                "price": request.form.get("price", ""),
                "quantity": request.form.get("quantity", ""),
            }
            cleaned, errors = storage.validate_item_data(
                name=form_data["name"],
                category=form_data["category"],
                description=form_data["description"],
                price_raw=form_data["price"],
                quantity_raw=form_data["quantity"],
            )
            if errors:
                return (
                    render_template(
                        "item_form.html",
                        mode="add",
                        item=form_data,
                        errors=errors,
                        categories=categories,
                    ),
                    400,
                )

            created = storage.create_item(db_path=db_path, **cleaned)
            flash(f'Added "{created["name"]}" to the catalog.', "success")
            return redirect(url_for("index"))

        return render_template(
            "item_form.html",
            mode="add",
            item={"name": "", "category": "", "description": "", "price": "", "quantity": "1"},
            errors=[],
            categories=categories,
        )

    @flask_app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id: int):
        db_path = flask_app.config["DATABASE"]
        existing = storage.get_item(item_id, db_path=db_path)
        if existing is None:
            abort(404, description="Item not found.")

        categories = storage.get_categories(db_path=db_path)

        if request.method == "POST":
            _validate_csrf()
            form_data = {
                "id": item_id,
                "name": request.form.get("name", ""),
                "category": request.form.get("category", ""),
                "description": request.form.get("description", ""),
                "price": request.form.get("price", ""),
                "quantity": request.form.get("quantity", ""),
            }
            cleaned, errors = storage.validate_item_data(
                name=form_data["name"],
                category=form_data["category"],
                description=form_data["description"],
                price_raw=form_data["price"],
                quantity_raw=form_data["quantity"],
            )
            if errors:
                return (
                    render_template(
                        "item_form.html",
                        mode="edit",
                        item=form_data,
                        errors=errors,
                        categories=categories,
                    ),
                    400,
                )

            updated = storage.update_item(item_id=item_id, db_path=db_path, **cleaned)
            if updated is None:
                abort(404, description="Item not found.")

            flash(f'Updated "{updated["name"]}".', "success")
            return redirect(url_for("item_detail", item_id=item_id))

        return render_template(
            "item_form.html",
            mode="edit",
            item=existing,
            errors=[],
            categories=categories,
        )

    @flask_app.route("/items/<int:item_id>/delete", methods=["POST"])
    def delete_item_route(item_id: int):
        _validate_csrf()
        db_path = flask_app.config["DATABASE"]
        item = storage.get_item(item_id, db_path=db_path)
        if item is None:
            abort(404, description="Item not found.")

        storage.delete_item(item_id, db_path=db_path)
        flash(f'Deleted "{item["name"]}".', "success")
        return redirect(url_for("index"))

    @flask_app.route("/api/items", methods=["GET"])
    def api_items():
        db_path = flask_app.config["DATABASE"]
        category = request.args.get("category", "").strip()
        sort_by = request.args.get("sort", "newest").strip()
        items = storage.list_items(
            db_path=db_path, category=category or None, sort_by=sort_by
        )
        return jsonify({"count": len(items), "items": items})

    @flask_app.route("/api/search", methods=["GET"])
    def api_search():
        db_path = flask_app.config["DATABASE"]
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip()
        sort_by = request.args.get("sort", "newest").strip()
        items = storage.search_items(
            query=query,
            db_path=db_path,
            category=category or None,
            sort_by=sort_by,
        )
        return jsonify({"query": query, "count": len(items), "items": items})

    @flask_app.errorhandler(400)
    def handle_bad_request(error):
        return (
            render_template(
                "error.html",
                code=400,
                title="Bad Request",
                message=getattr(error, "description", "Your request could not be processed."),
            ),
            400,
        )

    @flask_app.errorhandler(404)
    def handle_not_found(error):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message=getattr(error, "description", "The requested resource was not found."),
            ),
            404,
        )

    @flask_app.errorhandler(500)
    def handle_server_error(_error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    return flask_app


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)

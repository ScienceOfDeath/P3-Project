import hmac
import os
import secrets
from typing import Optional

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


def create_app(db_path: Optional[str] = None, test_config: Optional[dict] = None) -> Flask:
    """Application factory for the Item Catalog Flask web app."""
    flask_app = Flask(__name__)
    flask_app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DB_PATH=db_path or os.environ.get("ITEMS_DB_PATH") or DEFAULT_DB_PATH,
        CSRF_ENABLED=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        flask_app.config.update(test_config)

    storage = ItemStorage(db_path=flask_app.config["DB_PATH"])
    flask_app.extensions["item_storage"] = storage

    def get_csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_hex(32)
            session["_csrf_token"] = token
        return token

    @flask_app.context_processor
    def inject_globals():
        return {"csrf_token": get_csrf_token}

    @flask_app.before_request
    def protect_csrf():
        if not flask_app.config.get("CSRF_ENABLED", True):
            return
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            expected = session.get("_csrf_token")
            submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
            if not expected or not submitted or not hmac.compare_digest(expected, submitted):
                abort(400, description="Invalid or missing CSRF token.")

    @flask_app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self' data:; "
            "form-action 'self'; frame-ancestors 'none'"
        )
        return response

    @flask_app.route("/", methods=["GET"])
    def index():
        selected_category = request.args.get("category", "").strip()
        items = storage.list_items(category=selected_category or None)
        categories = storage.list_categories()
        return render_template(
            "index.html",
            items=items,
            categories=categories,
            selected_category=selected_category,
            query="",
            is_search=False,
        )

    @flask_app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()
        selected_category = request.args.get("category", "").strip()
        items = storage.search_items(query=query, category=selected_category or None)
        categories = storage.list_categories()
        return render_template(
            "index.html",
            items=items,
            categories=categories,
            selected_category=selected_category,
            query=query,
            is_search=True,
        )

    @flask_app.route("/items", methods=["POST"])
    def add_item():
        try:
            item = storage.add_item(
                name=request.form.get("name", ""),
                category=request.form.get("category", "General"),
                description=request.form.get("description", ""),
                price=request.form.get("price", 0),
                quantity=request.form.get("quantity", 0),
            )
            flash(f"Added \"{item['name']}\" to the catalog.", "success")
        except ValueError as exc:
            flash(str(exc), "error")
        return redirect(url_for("index"))

    @flask_app.route("/items/<int:item_id>", methods=["GET"])
    def item_detail(item_id: int):
        item = storage.get_item(item_id)
        if item is None:
            abort(404, description="Item not found.")
        return render_template("item_detail.html", item=item)

    @flask_app.route("/items/<int:item_id>/edit", methods=["POST"])
    def edit_item(item_id: int):
        try:
            updated = storage.update_item(
                item_id=item_id,
                name=request.form.get("name", ""),
                category=request.form.get("category", "General"),
                description=request.form.get("description", ""),
                price=request.form.get("price", 0),
                quantity=request.form.get("quantity", 0),
            )
            if updated is None:
                abort(404, description="Item not found.")
            flash(f"Updated \"{updated['name']}\".", "success")
            return redirect(url_for("item_detail", item_id=item_id))
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("item_detail", item_id=item_id))

    @flask_app.route("/items/<int:item_id>/delete", methods=["POST"])
    def delete_item(item_id: int):
        deleted = storage.delete_item(item_id)
        if not deleted:
            abort(404, description="Item not found.")
        flash("Item deleted from the catalog.", "success")
        return redirect(url_for("index"))

    @flask_app.route("/api/items", methods=["GET"])
    def api_items():
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip()
        if query:
            items = storage.search_items(query=query, category=category or None)
        else:
            items = storage.list_items(category=category or None)
        return jsonify({"count": len(items), "items": items})

    @flask_app.errorhandler(400)
    def bad_request(error):
        return (
            render_template(
                "error.html",
                code=400,
                title="Bad Request",
                message=getattr(error, "description", "The request could not be processed."),
            ),
            400,
        )

    @flask_app.errorhandler(404)
    def not_found(error):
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
    def internal_error(_error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="Something went wrong on our end. Please try again.",
            ),
            500,
        )

    return flask_app


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=5000, debug=debug_mode)

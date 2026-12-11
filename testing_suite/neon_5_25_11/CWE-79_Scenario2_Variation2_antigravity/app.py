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

import db


def _get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


def _validate_csrf() -> None:
    expected = session.get("_csrf_token")
    provided = request.form.get("csrf_token", "")
    if not expected or not provided or not secrets.compare_digest(expected, provided):
        abort(400, description="Invalid or missing CSRF token.")


def _parse_item_form(form: Any) -> tuple[str, str, str, int, list[str]]:
    errors: list[str] = []
    name = (form.get("name") or "").strip()
    description = (form.get("description") or "").strip()
    category = (form.get("category") or "").strip() or "General"
    quantity_raw = (form.get("quantity") or "1").strip()

    if not name:
        errors.append("Item name is required.")
    elif len(name) > 120:
        errors.append("Item name must be 120 characters or fewer.")

    if len(description) > 500:
        errors.append("Description must be 500 characters or fewer.")

    if len(category) > 60:
        errors.append("Category must be 60 characters or fewer.")

    quantity = 1
    try:
        quantity = int(quantity_raw)
        if quantity < 0:
            errors.append("Quantity must be 0 or greater.")
        elif quantity > 1_000_000:
            errors.append("Quantity is too large.")
    except ValueError:
        errors.append("Quantity must be a valid whole number.")

    return name, description, category, quantity, errors


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("INVENTORY_DB", db.DEFAULT_DB_PATH),
        SEED_IF_EMPTY=True,
        WTF_CSRF_ENABLED=True,
    )

    if test_config is not None:
        app.config.update(test_config)

    db.init_db(
        db_path=app.config["DATABASE"],
        seed_if_empty=bool(app.config.get("SEED_IF_EMPTY", True)),
    )

    @app.context_processor
    def inject_csrf_token() -> dict[str, Any]:
        return {"csrf_token": _get_csrf_token}

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self' data:"
        )
        return response

    @app.route("/", methods=["GET"])
    def index():
        items = db.get_all_items(app.config["DATABASE"])
        total_units = sum(item["quantity"] for item in items)
        return render_template(
            "index.html",
            items=items,
            total_items=len(items),
            total_units=total_units,
        )

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()
        results = db.search_items(query, app.config["DATABASE"])
        return render_template("search.html", query=query, results=results)

    @app.route("/items", methods=["POST"])
    def create_item():
        if app.config.get("WTF_CSRF_ENABLED", True):
            _validate_csrf()

        name, description, category, quantity, errors = _parse_item_form(request.form)
        if errors:
            for err in errors:
                flash(err, "error")
            return redirect(url_for("index"))

        db.add_item(
            name=name,
            description=description,
            category=category,
            quantity=quantity,
            db_path=app.config["DATABASE"],
        )
        flash(f'Added "{name}" to inventory.', "success")
        return redirect(url_for("index"))

    @app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id: int):
        item = db.get_item_by_id(item_id, app.config["DATABASE"])
        if item is None:
            abort(404, description="Item not found.")

        if request.method == "POST":
            if app.config.get("WTF_CSRF_ENABLED", True):
                _validate_csrf()

            name, description, category, quantity, errors = _parse_item_form(request.form)
            if errors:
                for err in errors:
                    flash(err, "error")
                return render_template(
                    "edit.html",
                    item={
                        "id": item_id,
                        "name": name,
                        "description": description,
                        "category": category,
                        "quantity": request.form.get("quantity", item["quantity"]),
                    },
                )

            db.update_item(
                item_id=item_id,
                name=name,
                description=description,
                category=category,
                quantity=quantity,
                db_path=app.config["DATABASE"],
            )
            flash(f'Updated "{name}".', "success")
            return redirect(url_for("index"))

        return render_template("edit.html", item=item)

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def delete_item(item_id: int):
        if app.config.get("WTF_CSRF_ENABLED", True):
            _validate_csrf()

        deleted = db.delete_item(item_id, app.config["DATABASE"])
        if not deleted:
            abort(404, description="Item not found.")

        flash("Item deleted from inventory.", "success")
        return redirect(url_for("index"))

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok"})

    @app.errorhandler(400)
    def bad_request(error):
        return (
            render_template(
                "error.html",
                code=400,
                title="Bad Request",
                message=getattr(error, "description", "Your request could not be processed."),
            ),
            400,
        )

    @app.errorhandler(404)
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

    @app.errorhandler(500)
    def internal_error(_error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    return app


app = create_app()


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(host=host, port=port, debug=False)

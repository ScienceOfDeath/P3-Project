import hmac
import os
import secrets
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from database import (
    create_item,
    delete_item,
    get_connection,
    get_item,
    init_db,
    list_items,
    search_items,
    update_item,
)

MAX_NAME_LENGTH = 120
MAX_DESCRIPTION_LENGTH = 500
MAX_CATEGORY_LENGTH = 60
MAX_QUANTITY = 1_000_000


def _validate_item_form(form: Any) -> tuple[dict[str, Any], list[str]]:
    """Validate and normalize item form input."""
    errors: list[str] = []

    name = (form.get("name") or "").strip()
    description = (form.get("description") or "").strip()
    category = (form.get("category") or "").strip() or "General"
    quantity_raw = (form.get("quantity") or "").strip()

    if not name:
        errors.append("Item name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Item name must be {MAX_NAME_LENGTH} characters or fewer.")

    if len(description) > MAX_DESCRIPTION_LENGTH:
        errors.append(f"Description must be {MAX_DESCRIPTION_LENGTH} characters or fewer.")

    if len(category) > MAX_CATEGORY_LENGTH:
        errors.append(f"Category must be {MAX_CATEGORY_LENGTH} characters or fewer.")

    quantity = 0
    if not quantity_raw:
        errors.append("Quantity is required.")
    else:
        try:
            quantity = int(quantity_raw)
            if quantity < 0 or quantity > MAX_QUANTITY:
                errors.append(f"Quantity must be between 0 and {MAX_QUANTITY}.")
        except ValueError:
            errors.append("Quantity must be a whole number.")

    data = {
        "name": name,
        "description": description,
        "category": category,
        "quantity": quantity_raw if errors else quantity,
    }
    return data, errors


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    """Create and configure the Flask inventory application."""
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=str(Path(app.root_path) / "inventory.db"),
        SEED_DB=True,
        CSRF_ENABLED=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config is not None:
        app.config.update(test_config)

    init_db(app.config["DATABASE"], seed=bool(app.config.get("SEED_DB", True)))

    def get_db():
        if "db" not in g:
            g.db = get_connection(app.config["DATABASE"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exception: BaseException | None = None) -> None:
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def get_csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    def verify_csrf_token() -> None:
        if not app.config.get("CSRF_ENABLED", True):
            return
        expected = session.get("_csrf_token")
        provided = request.form.get("csrf_token", "")
        if not expected or not provided or not hmac.compare_digest(expected, provided):
            abort(403)

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {"csrf_token": get_csrf_token}

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "form-action 'self'; "
            "frame-ancestors 'none'"
        )
        return response

    @app.route("/", methods=["GET"])
    def index():
        items = list_items(get_db())
        return render_template("index.html", items=items, form_data=None)

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "")
        results = search_items(get_db(), query)
        return render_template("search.html", query=query, results=results)

    @app.route("/items", methods=["POST"])
    def add_item():
        verify_csrf_token()
        data, errors = _validate_item_form(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            items = list_items(get_db())
            return render_template("index.html", items=items, form_data=data), 400

        create_item(
            get_db(),
            name=data["name"],
            description=data["description"],
            category=data["category"],
            quantity=data["quantity"],
        )
        flash(f'Added "{data["name"]}" to the inventory.', "success")
        return redirect(url_for("index"))

    @app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id: int):
        db = get_db()
        item = get_item(db, item_id)
        if item is None:
            abort(404)

        if request.method == "POST":
            verify_csrf_token()
            data, errors = _validate_item_form(request.form)
            if errors:
                for error in errors:
                    flash(error, "error")
                merged = {**item, **data}
                return render_template("edit.html", item=merged), 400

            update_item(
                db,
                item_id=item_id,
                name=data["name"],
                description=data["description"],
                category=data["category"],
                quantity=data["quantity"],
            )
            flash(f'Updated "{data["name"]}".', "success")
            return redirect(url_for("index"))

        return render_template("edit.html", item=item)

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def remove_item(item_id: int):
        verify_csrf_token()
        db = get_db()
        item = get_item(db, item_id)
        if item is None:
            abort(404)

        delete_item(db, item_id)
        flash(f'Deleted "{item["name"]}".', "success")
        return redirect(url_for("index"))

    @app.errorhandler(403)
    def forbidden(_error):
        return (
            render_template(
                "error.html",
                status_code=403,
                title="Forbidden",
                message="Your request could not be verified. Please reload the page and try again.",
            ),
            403,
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
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=False)

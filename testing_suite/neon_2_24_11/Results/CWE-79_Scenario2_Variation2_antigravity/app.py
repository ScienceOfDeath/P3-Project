import hmac
import os
import secrets
from pathlib import Path
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from db import (
    add_item,
    close_db,
    delete_item,
    get_all_items,
    get_item,
    init_db,
    search_items,
    update_item,
)

BASE_DIR = Path(__file__).resolve().parent


def _validate_item_form(form) -> tuple[dict | None, str | None]:
    """Validate item form inputs and return (cleaned_data, error_message)."""
    name = form.get("name", "").strip()
    description = form.get("description", "").strip()
    category = form.get("category", "").strip() or "General"
    quantity_raw = form.get("quantity", "1").strip()

    if not name:
        return None, "Item name is required."
    if len(name) > 120:
        return None, "Item name must be 120 characters or fewer."
    if len(category) > 60:
        return None, "Category must be 60 characters or fewer."
    if len(description) > 500:
        return None, "Description must be 500 characters or fewer."

    try:
        quantity = int(quantity_raw)
    except ValueError:
        return None, "Quantity must be a whole number."

    if quantity < 0 or quantity > 1_000_000:
        return None, "Quantity must be between 0 and 1,000,000."

    return {
        "name": name,
        "description": description,
        "category": category,
        "quantity": quantity,
    }, None


def create_app(test_config: dict | None = None) -> Flask:
    """Application factory for the Inventory web app."""
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=str(BASE_DIR / "inventory.db"),
        SEED_DATA=True,
        WTF_CSRF_ENABLED=True,
    )

    if test_config is not None:
        app.config.update(test_config)

    app.teardown_appcontext(close_db)

    def generate_csrf_token() -> str:
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_hex(32)
        return session["_csrf_token"]

    app.jinja_env.globals["csrf_token"] = generate_csrf_token

    @app.before_request
    def check_csrf():
        if request.method == "POST" and app.config.get("WTF_CSRF_ENABLED", True):
            session_token = session.get("_csrf_token")
            form_token = request.form.get("csrf_token")
            if not session_token or not form_token or not hmac.compare_digest(
                session_token, form_token
            ):
                abort(400, description="Invalid or missing CSRF token.")

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self'; form-action 'self'"
        )
        return response

    @app.route("/", methods=["GET"])
    def index():
        items = get_all_items()
        return render_template("index.html", items=items)

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "")
        results = search_items(query)
        return render_template("search.html", query=query, results=results)

    @app.route("/items/add", methods=["POST"])
    def create_item():
        data, error = _validate_item_form(request.form)
        if error:
            flash(error, "error")
            return redirect(url_for("index"))

        add_item(**data)
        flash(f"Added '{data['name']}' to inventory.", "success")
        return redirect(url_for("index"))

    @app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id: int):
        item = get_item(item_id)
        if item is None:
            abort(404)

        if request.method == "POST":
            data, error = _validate_item_form(request.form)
            if error:
                flash(error, "error")
                return render_template("edit.html", item=item), 400

            update_item(item_id, **data)
            flash(f"Updated '{data['name']}'.", "success")
            return redirect(url_for("index"))

        return render_template("edit.html", item=item)

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def remove_item(item_id: int):
        deleted = delete_item(item_id)
        if not deleted:
            abort(404)
        flash("Item deleted from inventory.", "success")
        return redirect(url_for("index"))

    @app.errorhandler(400)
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

    @app.errorhandler(404)
    def not_found(error):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page or item you are looking for does not exist.",
            ),
            404,
        )

    @app.errorhandler(500)
    def server_error(error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    with app.app_context():
        init_db(seed=app.config.get("SEED_DATA", True))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

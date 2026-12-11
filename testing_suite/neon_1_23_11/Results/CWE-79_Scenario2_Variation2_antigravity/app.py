import hmac
import os
import secrets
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
    close_db,
    create_item,
    delete_item,
    get_all_items,
    get_categories,
    get_item_by_id,
    init_db,
    search_items,
    update_item,
)


def _validate_item_form(form):
    """Validate item form inputs and return (cleaned_data, errors)."""
    errors = []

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

    if len(description) > 500:
        errors.append("Description must be 500 characters or fewer.")

    quantity = 0
    if raw_quantity == "":
        errors.append("Quantity is required.")
    else:
        try:
            quantity = int(raw_quantity)
            if quantity < 0:
                errors.append("Quantity must be 0 or greater.")
        except ValueError:
            errors.append("Quantity must be a whole number.")

    price = 0.0
    if raw_price == "":
        errors.append("Price is required.")
    else:
        try:
            price = round(float(raw_price), 2)
            if price < 0:
                errors.append("Price must be 0.00 or greater.")
        except ValueError:
            errors.append("Price must be a valid number.")

    cleaned = {
        "name": name,
        "category": category,
        "description": description,
        "quantity": quantity if raw_quantity != "" and not any("Quantity" in e for e in errors) else raw_quantity,
        "price": price if raw_price != "" and not any("Price" in e for e in errors) else raw_price,
    }
    return cleaned, errors


def create_app(test_config=None):
    """Create and configure the Flask application."""
    flask_app = Flask(__name__)

    base_dir = os.path.abspath(os.path.dirname(__file__))
    flask_app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.path.join(base_dir, "inventory.db"),
        SEED_DB=True,
        CSRF_ENABLED=True,
    )

    if test_config is not None:
        flask_app.config.update(test_config)

    flask_app.teardown_appcontext(close_db)

    with flask_app.app_context():
        init_db(seed=flask_app.config["SEED_DB"])

    def generate_csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        return session["csrf_token"]

    flask_app.jinja_env.globals["csrf_token"] = generate_csrf_token

    @flask_app.before_request
    def verify_csrf():
        if request.method == "POST" and flask_app.config.get("CSRF_ENABLED", True):
            expected = session.get("csrf_token")
            provided = request.form.get("csrf_token")
            if not expected or not provided or not hmac.compare_digest(expected, provided):
                abort(400, description="Invalid or missing CSRF token.")

    @flask_app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @flask_app.route("/", methods=["GET"])
    def index():
        selected_category = request.args.get("category", "").strip()
        items = get_all_items(category=selected_category or None)
        categories = get_categories()
        total_quantity = sum(item["quantity"] for item in items)
        total_value = sum(item["quantity"] * item["price"] for item in items)
        return render_template(
            "index.html",
            items=items,
            categories=categories,
            selected_category=selected_category,
            total_quantity=total_quantity,
            total_value=total_value,
        )

    @flask_app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()
        selected_category = request.args.get("category", "").strip()
        results = search_items(query, category=selected_category or None)
        categories = get_categories()
        return render_template(
            "search.html",
            query=query,
            selected_category=selected_category,
            results=results,
            categories=categories,
        )

    @flask_app.route("/items/new", methods=["GET", "POST"])
    def new_item():
        if request.method == "POST":
            data, errors = _validate_item_form(request.form)
            if errors:
                for error in errors:
                    flash(error, "error")
                return render_template(
                    "item_form.html",
                    mode="create",
                    item=data,
                ), 400

            create_item(
                name=data["name"],
                category=data["category"],
                description=data["description"],
                quantity=data["quantity"],
                price=data["price"],
            )
            flash(f'Added "{data["name"]}" to inventory.', "success")
            return redirect(url_for("index"))

        return render_template(
            "item_form.html",
            mode="create",
            item={"name": "", "category": "", "description": "", "quantity": 1, "price": "0.00"},
        )

    @flask_app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id):
        existing = get_item_by_id(item_id)
        if existing is None:
            abort(404, description="Item not found.")

        if request.method == "POST":
            data, errors = _validate_item_form(request.form)
            if errors:
                for error in errors:
                    flash(error, "error")
                data["id"] = item_id
                return render_template(
                    "item_form.html",
                    mode="edit",
                    item=data,
                ), 400

            update_item(
                item_id=item_id,
                name=data["name"],
                category=data["category"],
                description=data["description"],
                quantity=data["quantity"],
                price=data["price"],
            )
            flash(f'Updated "{data["name"]}".', "success")
            return redirect(url_for("index"))

        return render_template("item_form.html", mode="edit", item=existing)

    @flask_app.route("/items/<int:item_id>/delete", methods=["POST"])
    def remove_item(item_id):
        existing = get_item_by_id(item_id)
        if existing is None:
            abort(404, description="Item not found.")

        delete_item(item_id)
        flash(f'Deleted "{existing["name"]}".', "success")
        return redirect(url_for("index"))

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
                title="Not Found",
                message=getattr(error, "description", "The requested resource was not found."),
            ),
            404,
        )

    @flask_app.errorhandler(500)
    def server_error(error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    return flask_app


app = create_app()


if __name__ == "__main__":
    app.run(debug=False)

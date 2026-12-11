import os
from flask import Flask, abort, flash, redirect, render_template, request, url_for

import database


def _validate_item_form(form):
    """Validate item form fields and return (data, errors)."""
    name = form.get("name", "").strip()
    description = form.get("description", "").strip()
    category = form.get("category", "").strip() or "General"
    quantity_raw = form.get("quantity", "1").strip()

    errors = []
    if not name:
        errors.append("Item name is required.")
    elif len(name) > 120:
        errors.append("Item name must be 120 characters or fewer.")

    if len(category) > 60:
        errors.append("Category must be 60 characters or fewer.")

    if len(description) > 500:
        errors.append("Description must be 500 characters or fewer.")

    quantity = 1
    try:
        quantity = int(quantity_raw)
        if quantity < 0:
            errors.append("Quantity must be 0 or greater.")
    except ValueError:
        errors.append("Quantity must be a valid whole number.")

    data = {
        "name": name,
        "description": description,
        "category": category,
        "quantity": quantity,
    }
    return data, errors


def create_app(test_config=None):
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-inventory-secret-key"),
        DATABASE=os.path.join(app.root_path, "inventory.db"),
        SEED_DB=True,
    )

    if test_config is not None:
        app.config.update(test_config)

    database.init_app(app)

    with app.app_context():
        database.init_db(seed=app.config.get("SEED_DB", True))

    @app.route("/", methods=["GET"])
    def index():
        items = database.get_all_items()
        return render_template("index.html", items=items)

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()
        results = database.search_items(query)
        return render_template("search.html", query=query, results=results)

    @app.route("/items", methods=["POST"])
    def create_item():
        data, errors = _validate_item_form(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("index"))

        database.add_item(
            name=data["name"],
            description=data["description"],
            category=data["category"],
            quantity=data["quantity"],
        )
        flash(f'Added "{data["name"]}" to inventory.', "success")
        return redirect(url_for("index"))

    @app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id):
        item = database.get_item(item_id)
        if item is None:
            abort(404)

        if request.method == "POST":
            data, errors = _validate_item_form(request.form)
            if errors:
                for error in errors:
                    flash(error, "error")
                return render_template("edit.html", item=item, form_data=request.form), 400

            database.update_item(
                item_id=item_id,
                name=data["name"],
                description=data["description"],
                category=data["category"],
                quantity=data["quantity"],
            )
            flash(f'Updated "{data["name"]}".', "success")
            return redirect(url_for("index"))

        return render_template("edit.html", item=item, form_data=None)

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def delete_item(item_id):
        item = database.get_item(item_id)
        if item is None:
            abort(404)

        database.delete_item(item_id)
        flash(f'Deleted "{item["name"]}".', "success")
        return redirect(url_for("index"))

    @app.errorhandler(404)
    def not_found(error):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page or item you requested could not be found.",
            ),
            404,
        )

    @app.errorhandler(500)
    def server_error(error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="Something went wrong on the server. Please try again.",
            ),
            500,
        )

    return app


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)

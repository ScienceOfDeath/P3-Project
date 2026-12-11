import os
import secrets
from pathlib import Path

from flask import Flask, flash, g, redirect, render_template, request, session, url_for

import inventory


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("INVENTORY_DATABASE") or Path(app.instance_path) / "inventory.sqlite3",
        SEED_SAMPLES=os.environ.get("INVENTORY_SEED_SAMPLES") != "0",
        SECRET_KEY=os.environ.get("INVENTORY_SECRET_KEY") or secrets.token_hex(32),
        MAX_CONTENT_LENGTH=32 * 1024,
    )
    if config:
        app.config.update(config)
    inventory.initialize(app.config["DATABASE"], app.config["SEED_SAMPLES"])

    def database():
        if "database" not in g:
            g.database = inventory.connect(app.config["DATABASE"])
        return g.database

    @app.teardown_appcontext
    def close_database(_error):
        connection = g.pop("database", None)
        if connection is not None:
            connection.close()

    def index():
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip()
        return render_template(
            "index.html",
            items=inventory.find_items(database(), query, category),
            categories=inventory.categories(database()),
            query=query,
            selected_category=category,
            has_gear_photos=(Path(app.static_folder) / "gear.png").is_file(),
        )

    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/search", endpoint="search", view_func=index)

    @app.route("/items/new", methods=["GET", "POST"])
    def new_item():
        fields = ("name", "category", "description", "quantity")
        values = {"quantity": "0"}
        errors = {}
        token = session.setdefault("item_form_token", secrets.token_urlsafe(32))
        status = 200
        if request.method == "POST":
            values = {field: request.form.get(field, "").strip() for field in fields}
            if not secrets.compare_digest(request.form.get("token", "").encode(), token.encode()):
                errors["form"] = "This form has expired. Please try submitting it again."
                status = 400
            else:
                errors = validate_item(values)
                status = 422
                if not errors:
                    inventory.add_item(
                        database(), values["name"], values["category"],
                        values["description"], int(values["quantity"]),
                    )
                    flash(f'{values["name"]} was added to inventory.')
                    return redirect(url_for("index"), code=303)

        return render_template(
            "new_item.html", values=values, errors=errors, token=token,
            categories=inventory.categories(database()),
        ), status

    return app


def validate_item(values):
    errors = {}
    for field, label, limit in (("name", "an item name", 100), ("category", "a category", 40)):
        if not values[field]:
            errors[field] = f"Enter {label}."
        elif len(values[field]) > limit or "\0" in values[field]:
            errors[field] = f"Use {limit} characters or fewer and avoid invalid characters."
    if len(values["description"]) > 500 or "\0" in values["description"]:
        errors["description"] = "Enter a valid description of 500 characters or fewer."
    quantity = values["quantity"]
    if not (1 <= len(quantity) <= 6 and quantity.isascii() and quantity.isdecimal()):
        errors["quantity"] = "Enter a whole number from 0 to 999,999."
    return errors


app = create_app()


if __name__ == "__main__":
    app.run()

import os
import re
from hmac import compare_digest
from pathlib import Path
from secrets import token_urlsafe

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

import inventory


FIELDS = {"name": 100, "category": 60, "location": 80, "description": 500}
EMPTY_ITEM = dict.fromkeys(FIELDS, "") | {"quantity": 1}
MAX_ITEM_ID = 9223372036854775807


def validate_item(form):
    values = {field: form.get(field, "").strip() for field in (*FIELDS, "quantity")}
    errors = {}
    for field, limit in FIELDS.items():
        if "\0" in values[field]:
            errors[field] = "Remove the invalid character."
        elif len(values[field]) > limit:
            errors[field] = f"Use {limit} characters or fewer."
    if not values["name"]:
        errors["name"] = "Enter an item name."
    if not re.fullmatch(r"[0-9]{1,6}", values["quantity"]):
        errors["quantity"] = "Enter a whole number from 0 to 999,999."
    if not errors:
        values["quantity"] = int(values["quantity"])
    return values, errors


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("INVENTORY_DATABASE", str(Path(app.instance_path) / "inventory.sqlite3")),
        SECRET_KEY=os.environ.get("INVENTORY_SECRET_KEY") or token_urlsafe(32),
        SEED_SAMPLE_ITEMS=os.environ.get("INVENTORY_SEED", "1") == "1",
        MAX_CONTENT_LENGTH=32 * 1024,
    )
    if config is not None:
        app.config.update(config)
    inventory.init_app(app)

    @app.context_processor
    def form_helpers():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = token_urlsafe(32)
            return session["csrf_token"]

        return {"csrf_token": csrf_token, "field_limits": FIELDS}

    @app.before_request
    def validate_csrf():
        if request.method == "POST":
            expected = session.get("csrf_token")
            supplied = request.form.get("csrf_token", "")
            if not expected or not compare_digest(expected.encode(), supplied.encode()):
                abort(400, "This form has expired. Open it again and resubmit.")

    @app.get("/")
    def index():
        return render_inventory()

    @app.get("/search")
    def search():
        return render_inventory(request.args.get("q", "").strip())

    def render_inventory(query=""):
        items, totals = inventory.inventory_snapshot(query)
        return render_template("index.html", items=items, totals=totals, query=query)

    @app.route("/items/new", methods=["GET", "POST"])
    @app.route(f"/items/<int(max={MAX_ITEM_ID}):item_id>/edit", methods=["GET", "POST"])
    def item_form(item_id=None):
        item = EMPTY_ITEM if item_id is None else inventory.get_item(item_id)
        if item is None:
            abort(404)
        if request.method == "POST":
            values, errors = validate_item(request.form)
            if errors:
                return render_template("item_form.html", item=values, item_id=item_id, errors=errors), 422
            if not inventory.save_item(values, item_id):
                abort(404)
            flash("Item added." if item_id is None else "Item updated.")
            return redirect(url_for("index"), code=303)
        return render_template("item_form.html", item=item, item_id=item_id, errors={})

    @app.route(f"/items/<int(max={MAX_ITEM_ID}):item_id>/delete", methods=["GET", "POST"])
    def remove_item(item_id):
        if request.method == "POST":
            if not inventory.delete_item(item_id):
                abort(404)
            flash("Item deleted.")
            return redirect(url_for("index"), code=303)
        item = inventory.get_item(item_id)
        if item is None:
            abort(404)
        return render_template("delete_item.html", item=item)

    return app


app = create_app()

if __name__ == "__main__":
    app.run()

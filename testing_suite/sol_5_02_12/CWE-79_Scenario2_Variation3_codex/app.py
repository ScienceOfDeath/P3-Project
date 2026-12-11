import os
import secrets
import sqlite3
from pathlib import Path

from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect


ITEM_FIELDS = {"name": 120, "category": 60, "location": 120, "description": 1000}
MAX_QUANTITY = 999_999_999
MAX_SEARCH_LENGTH = 200


def get_db():
    if "db" not in g:
        path = Path(current_app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        db = g.db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        db.create_function("casefold", 1, str.casefold, deterministic=True)
        db.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
                category TEXT NOT NULL DEFAULT '' CHECK (length(category) <= 60),
                quantity INTEGER NOT NULL CHECK (quantity BETWEEN 0 AND 999999999),
                location TEXT NOT NULL DEFAULT '' CHECK (length(location) <= 120),
                description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 1000)
            )
        """)
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def get_item(item_id):
    if item_id > 2**63 - 1:
        abort(404)
    item = get_db().execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        abort(404)
    return item


def read_item_form():
    values = {field: request.form.get(field, "").strip() for field in ITEM_FIELDS}
    values["quantity"] = request.form.get("quantity", "").strip()
    errors = {}
    for field, max_length in ITEM_FIELDS.items():
        if len(values[field]) > max_length:
            errors[field] = f"Enter {max_length} characters or fewer."
        elif "\x00" in values[field]:
            errors[field] = "Remove the null character."
    if not values["name"]:
        errors["name"] = "Enter an item name."

    quantity = values["quantity"]
    digits = quantity.lstrip("0") or "0"
    if not (quantity.isascii() and quantity.isdecimal() and len(digits) <= len(str(MAX_QUANTITY))):
        errors["quantity"] = f"Enter a whole number from 0 to {MAX_QUANTITY:,}."
    else:
        values["quantity"] = int(digits)
    return values, errors


def item_list(query=""):
    if len(query) > MAX_SEARCH_LENGTH:
        return render_template(
            "index.html", items=[], query=query,
            search_error=f"Enter {MAX_SEARCH_LENGTH} characters or fewer.",
        ), 400

    terms = [term.casefold() for term in query.split()]
    sql = "SELECT * FROM items"
    if terms:
        match = "instr(casefold(name || ' ' || category || ' ' || location || ' ' || description), ?) > 0"
        sql += " WHERE " + " AND ".join([match] * len(terms))
    items = get_db().execute(sql + " ORDER BY casefold(name), id", terms).fetchall()
    return render_template("index.html", items=items, query=query)


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("INVENTORY_DATABASE") or Path(app.instance_path) / "inventory.sqlite3",
        SECRET_KEY=os.environ.get("INVENTORY_SECRET_KEY") or secrets.token_hex(32),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config is not None:
        app.config.update(config)
    app.teardown_appcontext(close_db)
    CSRFProtect(app)

    app.add_url_rule("/", endpoint="index", view_func=item_list)

    @app.get("/search")
    def search():
        return item_list(request.args.get("q", "").strip())

    @app.route("/items/new", methods=["GET", "POST"])
    def add_item():
        return item_form()

    @app.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    def edit_item(item_id):
        return item_form(get_item(item_id))

    @app.route("/items/<int:item_id>/delete", methods=["GET", "POST"])
    def delete_item(item_id):
        item = get_item(item_id)
        if request.method == "GET":
            return render_template("delete.html", item=item)
        db = get_db()
        with db:
            deleted = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
            if deleted.rowcount == 0:
                abort(404)
        flash(f'“{item["name"]}” deleted.')
        return redirect(url_for("index"), code=303)

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", title="Page not found",
                               message="This page or item may have been moved or deleted."), 404

    @app.errorhandler(CSRFError)
    def invalid_form(_error):
        return render_template("error.html", title="Form expired",
                               message="Return to the inventory and try submitting the form again."), 400

    return app


def item_form(item=None):
    if request.method == "GET":
        values = item if item is not None else {"quantity": 1}
        return render_template("item_form.html", item=item, values=values, errors={})

    values, errors = read_item_form()
    if errors:
        return render_template("item_form.html", item=item, values=values, errors=errors), 422

    db = get_db()
    with db:
        if item is None:
            db.execute("""
                INSERT INTO items (name, category, quantity, location, description)
                VALUES (:name, :category, :quantity, :location, :description)
            """, values)
            action = "added"
        else:
            values["id"] = item["id"]
            updated = db.execute("""
                UPDATE items SET name = :name, category = :category, quantity = :quantity,
                    location = :location, description = :description
                WHERE id = :id
            """, values)
            if updated.rowcount == 0:
                abort(404)
            action = "updated"
    flash(f'“{values["name"]}” {action}.')
    return redirect(url_for("index"), code=303)


app = create_app()


if __name__ == "__main__":
    app.run()

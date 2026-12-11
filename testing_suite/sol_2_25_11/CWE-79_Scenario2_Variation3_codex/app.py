import os
import re
import secrets
import sqlite3
from pathlib import Path

import click
from flask import Flask, current_app, flash, g, redirect, render_template, request, url_for
from flask.cli import with_appcontext
from flask_wtf.csrf import CSRFError, CSRFProtect


SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    category TEXT NOT NULL CHECK (length(trim(category)) BETWEEN 1 AND 60),
    location TEXT NOT NULL CHECK (length(location) <= 80),
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 0 AND 999999),
    notes TEXT NOT NULL CHECK (length(notes) <= 500)
)
"""

INSERT_ITEM = """
INSERT INTO items (name, category, location, quantity, notes)
VALUES (?, ?, ?, ?, ?)
"""

DEMO_ITEMS = [
    ("Packing tape", "Supplies", "Packing station", 18, "Clear, 48 mm"),
    ("Power drill", "Tools", "Cabinet B", 3, "Includes batteries and charger"),
    ("Cotton work gloves", "Safety", "Shelf A3", 24, "Medium and large"),
    ("USB-C cables", "Electronics", "Drawer C2", 12, "1 m braided cables"),
    ("Shipping boxes", "Supplies", "Shelf A1", 40, "Medium, flat-packed"),
    ("Measuring tape", "Tools", "Cabinet B", 6, "5 m retractable tape"),
    ("Safety glasses", "Safety", "Shelf A3", 14, "Clear, anti-fog lenses"),
    ("Label maker", "Equipment", "Packing station", 2, "Includes spare label roll"),
]


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.create_function("casefold", 1, str.casefold, deterministic=True)
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("INVENTORY_DB") or Path(app.instance_path) / "inventory.sqlite3",
        SECRET_KEY=os.environ.get("INVENTORY_SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_NAME="stockroom_session",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    app.config.update(config or {})
    database = Path(app.config["DATABASE"]).expanduser().resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    app.config["DATABASE"] = database
    app.teardown_appcontext(close_db)
    with app.app_context():
        db = get_db()
        with db:
            db.execute(SCHEMA)

    CSRFProtect(app)
    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/search", view_func=search)
    app.add_url_rule("/items/new", view_func=add_item, methods=["GET", "POST"])
    app.register_error_handler(CSRFError, invalid_form)
    app.cli.add_command(load_demo)
    return app


def render_inventory(query="", category=""):
    db = get_db()
    terms = query.casefold().split()
    conditions = []
    params = []
    for term in terms:
        conditions.append("""(
            instr(casefold(name), ?) > 0 OR instr(casefold(category), ?) > 0 OR
            instr(casefold(location), ?) > 0 OR instr(casefold(notes), ?) > 0
        )""")
        params.extend([term] * 4)
    if category:
        conditions.append("casefold(category) = ?")
        params.append(category.casefold())

    statement = "SELECT * FROM items"
    if conditions:
        statement += " WHERE " + " AND ".join(conditions)
    items = db.execute(statement + " ORDER BY casefold(name), id", params).fetchall()
    summary = db.execute("""
        SELECT count(*) AS items, coalesce(sum(quantity), 0) AS units,
               count(DISTINCT nullif(casefold(location), '')) AS locations
        FROM items
    """).fetchone()
    categories = db.execute("""
        SELECT min(category) AS name, casefold(category) AS value
        FROM items GROUP BY casefold(category) ORDER BY value
    """).fetchall()
    return render_template(
        "index.html", items=items, summary=summary, categories=categories,
        query=query, category=category.casefold(),
    )


def index():
    return render_inventory()


def search():
    query = request.args.get("q", "")[:200].strip()
    category = request.args.get("category", "")[:60].strip()
    return render_inventory(query, category)


def add_item():
    values = {"name": "", "category": "", "location": "", "quantity": "1", "notes": ""}
    errors = {}
    if request.method == "POST":
        values = {field: request.form.get(field, "").strip() for field in values}
        for field, limit in {"name": 100, "category": 60, "location": 80, "notes": 500}.items():
            if len(values[field]) > limit or "\x00" in values[field]:
                errors[field] = f"Use up to {limit} characters of plain text."
        if not values["name"]:
            errors["name"] = "Enter an item name."
        if not re.fullmatch(r"[0-9]{1,6}", values["quantity"]):
            errors["quantity"] = "Enter a whole number from 0 to 999,999."

        if not errors:
            db = get_db()
            with db:
                db.execute(INSERT_ITEM, (
                    values["name"], values["category"] or "General", values["location"],
                    int(values["quantity"]), values["notes"],
                ))
            flash(f'{values["name"]} was added to the inventory.')
            return redirect(url_for("index"), code=303)

    return render_template("add_item.html", values=values, errors=errors), 422 if errors else 200


def invalid_form(_error):
    values = {field: request.form.get(field, "") for field in (
        "name", "category", "location", "quantity", "notes",
    )}
    return render_template(
        "add_item.html", values=values, errors={},
        form_error="Your form session expired. Submit again to save your item.",
    ), 400


@click.command("load-demo")
@with_appcontext
def load_demo():
    """Add sample items to an empty inventory."""
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM items LIMIT 1").fetchone():
            click.echo("The inventory already contains items. No samples added.")
            return
        db.executemany(INSERT_ITEM, DEMO_ITEMS)
    click.echo(f"Added {len(DEMO_ITEMS)} sample items.")


app = create_app()


if __name__ == "__main__":
    app.run()

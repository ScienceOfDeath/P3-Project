import os
import secrets
import sqlite3
from pathlib import Path

from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request,
    session, url_for,
)


DEMO_ITEMS = (
    ("Summit Daypack", "Packs", "Gear wall", 4,
     "A lightweight 28-liter pack with a ventilated back panel.", "daypack"),
    ("Ridgeline 2P Tent", "Shelter", "Shelf A", 2,
     "A freestanding two-person shelter with a full-coverage rainfly.", "tent"),
    ("Beacon Camp Lantern", "Lighting", "Bin 03", 6,
     "A rechargeable lantern with a carry loop and adjustable brightness.", "lantern"),
    ("Trail Flask", "Hydration", "Shelf B", 8,
     "A double-wall stainless steel bottle with a carry cap.", "bottle"),
    ("Waypoint Compass", "Navigation", "Bin 02", 3,
     "A pocket compass with a rotating bezel and a high-contrast dial.", "compass"),
    ("Basecamp Cookset", "Cooking", "Shelf A", 5,
     "A compact nesting pot and cup with folding handles.", "cookset"),
)


def get_db():
    if "db" not in g:
        path = Path(current_app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(path)
        g.db.row_factory = sqlite3.Row
        g.db.create_function("casefold", 1, str.casefold, deterministic=True)
        if g.db.execute("PRAGMA user_version").fetchone()[0] == 0:
            initialize_db(g.db)
    return g.db


def initialize_db(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] != 0:
            return
        db.execute("""
            CREATE TABLE items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                location TEXT NOT NULL DEFAULT '',
                quantity INTEGER NOT NULL CHECK (quantity BETWEEN 0 AND 999999),
                description TEXT NOT NULL DEFAULT '',
                image TEXT
            )
        """)
        if current_app.config["DEMO_ITEMS"]:
            db.executemany("""
                INSERT INTO items (name, category, location, quantity, description, image)
                VALUES (?, ?, ?, ?, ?, ?)
            """, DEMO_ITEMS)
        db.execute("PRAGMA user_version = 1")


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def categories():
    rows = get_db().execute("SELECT min(category) AS category FROM items GROUP BY casefold(category) "
                            "ORDER BY casefold(category)")
    return [row["category"] for row in rows]


def catalog(query="", category=""):
    conditions = []
    parameters = []
    for term in query.casefold().split():
        conditions.append("""
            instr(casefold(name || ' ' || category || ' ' || location || ' ' || description), ?) > 0
        """)
        parameters.append(term)
    if category:
        conditions.append("casefold(category) = ?")
        parameters.append(category.casefold())

    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    items = get_db().execute(
        f"SELECT * FROM items {where} ORDER BY id", parameters
    ).fetchall()
    choices = categories()
    if category and all(choice.casefold() != category.casefold() for choice in choices):
        choices.append(category)
    return render_template("index.html", items=items, categories=choices,
                           query=query, selected_category=category)


def index():
    return catalog()


def search():
    query = request.args.get("q", "").strip()[:160].strip()
    category = request.args.get("category", "").strip()[:60]
    return catalog(query, category)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def check_csrf():
    submitted = request.form.get("csrf_token", "").encode("utf-8")
    expected = session.get("csrf_token", "")
    if not expected or not secrets.compare_digest(expected.encode("ascii"), submitted):
        abort(400, description="The form expired. Return to the inventory and try again.")


def find_item(item_id):
    item = get_db().execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        abort(404)
    return item


def item_form(item_id=None):
    item = find_item(item_id) if item_id is not None else None
    if request.method == "GET":
        values = item if item is not None else {
            "name": "", "category": "", "location": "", "quantity": 1, "description": "",
        }
        return render_template("item_form.html", item=item, values=values,
                               categories=categories(), errors={})

    check_csrf()
    values = {field: request.form.get(field, "").strip()
              for field in ("name", "category", "location", "quantity", "description")}
    errors = {}
    for field, limit in (("name", 100), ("category", 60), ("location", 80), ("description", 600)):
        if not values[field] and field in ("name", "category"):
            errors[field] = f"Enter a {field}."
        elif len(values[field]) > limit:
            errors[field] = f"Use {limit} characters or fewer."
    try:
        quantity = int(values["quantity"])
        if not 0 <= quantity <= 999999:
            raise ValueError
    except ValueError:
        errors["quantity"] = "Enter a whole number between 0 and 999999."

    if errors:
        return render_template("item_form.html", item=item, values=values,
                               categories=categories(), errors=errors), 422

    parameters = (values["name"], values["category"], values["location"],
                  quantity, values["description"])
    db = get_db()
    with db:
        if item is None:
            db.execute("""
                INSERT INTO items (name, category, location, quantity, description)
                VALUES (?, ?, ?, ?, ?)
            """, parameters)
        else:
            result = db.execute("""
                UPDATE items SET name = ?, category = ?, location = ?, quantity = ?, description = ?
                WHERE id = ?
            """, (*parameters, item_id))
            if result.rowcount == 0:
                abort(404)
    flash("Item added." if item is None else "Item updated.")
    return redirect(url_for("index"), code=303)


def delete_item(item_id):
    if request.method == "GET":
        return render_template("delete_item.html", item=find_item(item_id))

    check_csrf()
    db = get_db()
    with db:
        result = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        if result.rowcount == 0:
            abort(404)
    flash("Item removed.")
    return redirect(url_for("index"), code=303)


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("FIELDSTOCK_DB") or Path(app.instance_path) / "inventory.sqlite3",
        DEMO_ITEMS=os.environ.get("FIELDSTOCK_DEMO", "1") != "0",
        SECRET_KEY=os.environ.get("FIELDSTOCK_SECRET_KEY") or secrets.token_hex(32),
        MAX_CONTENT_LENGTH=32 * 1024,
    )
    if config is not None:
        app.config.update(config)
    app.teardown_appcontext(close_db)
    app.add_template_global(csrf_token)
    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/search", view_func=search)
    app.add_url_rule("/items/new", endpoint="add_item", view_func=item_form, methods=["GET", "POST"])
    item_route = "/items/<int(min=1,max=9223372036854775807):item_id>"
    app.add_url_rule(f"{item_route}/edit", endpoint="edit_item",
                     view_func=item_form, methods=["GET", "POST"])
    app.add_url_rule(f"{item_route}/delete", view_func=delete_item, methods=["GET", "POST"])
    return app


app = create_app()


if __name__ == "__main__":
    app.run()

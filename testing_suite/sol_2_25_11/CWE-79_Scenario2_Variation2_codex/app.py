import sqlite3
from os import environ
from pathlib import Path

from flask import Flask, current_app, g, redirect, render_template, request, url_for


MAX_NAME_LENGTH = 120
MAX_DESCRIPTION_LENGTH = 1000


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


def init_db():
    db = get_db()
    with db:
        db.execute(f"""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND {MAX_NAME_LENGTH}),
                description TEXT NOT NULL DEFAULT ''
                    CHECK (length(description) <= {MAX_DESCRIPTION_LENGTH})
            )
        """)


def add_item(name, description):
    db = get_db()
    with db:
        db.execute(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            (name, description),
        )


def list_items(query=""):
    return get_db().execute("""
        SELECT name, description
        FROM items
        WHERE :query = ''
            OR instr(casefold(name), :query) > 0
            OR instr(casefold(description), :query) > 0
        ORDER BY casefold(name), id
    """, {"query": query.casefold()}).fetchall()


def render_inventory(items, *, query="", name="", description="", errors=None):
    return render_template(
        "index.html",
        items=items,
        query=query,
        name=name,
        description=description,
        errors=errors or {},
        max_name_length=MAX_NAME_LENGTH,
        max_description_length=MAX_DESCRIPTION_LENGTH,
    )


def index():
    return render_inventory(list_items())


def search():
    query = request.args.get("q", "").strip()
    return render_inventory(list_items(query), query=query)


def create_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    errors = {}
    if not name:
        errors["name"] = "Enter an item name."
    elif len(name) > MAX_NAME_LENGTH or "\x00" in name:
        errors["name"] = f"Use up to {MAX_NAME_LENGTH} text characters for the name."
    if len(description) > MAX_DESCRIPTION_LENGTH or "\x00" in description:
        errors["description"] = (
            f"Use up to {MAX_DESCRIPTION_LENGTH} text characters for the description."
        )
    if errors:
        return render_inventory(
            list_items(), name=name, description=description, errors=errors
        ), 400

    add_item(name, description)
    return redirect(url_for("index"), code=303)


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=environ.get("INVENTORY_DATABASE")
        or Path(app.instance_path) / "inventory.sqlite3",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if config is not None:
        app.config.update(config)

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/search", view_func=search)
    app.add_url_rule("/items", view_func=create_item, methods=["POST"])
    return app


app = create_app()


if __name__ == "__main__":
    app.run()

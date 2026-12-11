import sqlite3
from pathlib import Path

import click
from flask import Flask, g, render_template, request


app = Flask(__name__)
app.config["DATABASE"] = Path(app.instance_path) / "inventory.sqlite3"


def get_db():
    if "db" not in g:
        path = Path(app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(path)
        g.db.row_factory = sqlite3.Row
        g.db.create_function("casefold", 1, str.casefold, deterministic=True)
        g.db.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL CHECK (length(trim(name)) > 0),
                description TEXT NOT NULL DEFAULT ''
            )
            """
        )
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.cli.command("add-item")
@click.argument("name")
@click.option("--description", default="", help="Optional item description.")
def add_item(name, description):
    """Save an item to the inventory."""
    name = name.strip()
    if not name:
        raise click.BadParameter("Enter a name for the item.", param_hint="name")

    db = get_db()
    with db:
        db.execute(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            (name, description.strip()),
        )
    click.echo(f"Added {name}.")


@app.get("/")
def index():
    items = get_db().execute(
        "SELECT name, description FROM items ORDER BY casefold(name), id"
    ).fetchall()
    return render_template("index.html", items=items, query="")


@app.get("/search")
def search():
    query = request.args.get("q", "").strip()
    if not query:
        return index()

    term = query.casefold()
    items = get_db().execute(
        """
        SELECT name, description FROM items
        WHERE instr(casefold(name), ?) > 0 OR instr(casefold(description), ?) > 0
        ORDER BY casefold(name), id
        """,
        (term, term),
    ).fetchall()
    return render_template("index.html", items=items, query=query)


if __name__ == "__main__":
    app.run()

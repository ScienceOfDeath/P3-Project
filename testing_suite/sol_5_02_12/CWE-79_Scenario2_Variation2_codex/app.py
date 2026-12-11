import sqlite3
from pathlib import Path

from flask import Flask, current_app, g, redirect, render_template, request, url_for


MAX_NAME_LENGTH = 120


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(DATABASE=Path(app.instance_path) / "inventory.sqlite3")
    if test_config is not None:
        app.config.update(test_config)

    @app.teardown_appcontext
    def close_database(_error):
        database = g.pop("database", None)
        if database is not None:
            database.close()

    @app.get("/")
    def index():
        return inventory_page()

    @app.get("/search")
    def search():
        return inventory_page(query=request.args.get("q", "").strip())

    @app.post("/items")
    def add_item():
        name = request.form.get("name", "").strip()
        if not name or len(name) > MAX_NAME_LENGTH or "\x00" in name:
            return inventory_page(
                name=name,
                error=f"Enter a valid item name between 1 and {MAX_NAME_LENGTH} characters.",
            ), 422

        database = get_database()
        with database:
            database.execute("INSERT INTO items (name) VALUES (?)", (name,))
        return redirect(url_for("index"), code=303)

    return app


def get_database():
    if "database" not in g:
        path = Path(current_app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        database = g.database = sqlite3.connect(path)
        database.row_factory = sqlite3.Row
        database.create_function("casefold", 1, str.casefold, deterministic=True)
        database.execute(
            f"""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL CHECK (
                    length(trim(name)) BETWEEN 1 AND {MAX_NAME_LENGTH}
                    AND instr(name, char(0)) = 0
                )
            )
            """
        )
    return g.database


def inventory_page(query="", name="", error=None):
    database = get_database()
    if query:
        items = database.execute(
            """
            SELECT name FROM items
            WHERE instr(casefold(name), ?) > 0
            ORDER BY casefold(name), id
            """,
            (query.casefold(),),
        ).fetchall()
    else:
        items = database.execute(
            "SELECT name FROM items ORDER BY casefold(name), id"
        ).fetchall()

    return render_template(
        "index.html",
        items=items,
        query=query,
        name=name,
        error=error,
        max_name_length=MAX_NAME_LENGTH,
    )


app = create_app()


if __name__ == "__main__":
    app.run()

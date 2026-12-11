import sqlite3
from pathlib import Path

from flask import Flask, current_app, g, redirect, render_template, request, url_for


MAX_NAME_LENGTH = 200


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.create_function("casefold", 1, str.casefold, deterministic=True)
    return g.db


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(DATABASE=Path(app.instance_path) / "inventory.sqlite3")
    app.config.from_prefixed_env()
    if test_config is not None:
        app.config.update(test_config)

    @app.teardown_appcontext
    def close_db(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
        with get_db() as db:
            db.execute(f"""
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND {MAX_NAME_LENGTH})
                )
            """)

    def render_inventory(query="", name="", error=None, status=200):
        items = get_db().execute(
            "SELECT name FROM items WHERE instr(casefold(name), ?) > 0 ORDER BY id DESC",
            (query.casefold(),),
        ).fetchall()
        return render_template(
            "index.html",
            items=items,
            query=query,
            name=name,
            error=error,
            max_name_length=MAX_NAME_LENGTH,
        ), status

    @app.get("/")
    def index():
        return render_inventory()

    @app.get("/search")
    def search():
        query = request.args.get("q", "").strip()
        if not query:
            return redirect(url_for("index"))
        return render_inventory(query=query)

    @app.post("/items")
    def add_item():
        name = request.form.get("name", "").strip()
        if not 1 <= len(name) <= MAX_NAME_LENGTH or "\0" in name:
            return render_inventory(
                name=name,
                error=f"Enter a name between 1 and {MAX_NAME_LENGTH} characters.",
                status=400,
            )

        with get_db() as db:
            db.execute("INSERT INTO items (name) VALUES (?)", (name,))
        return redirect(url_for("index"), code=303)

    return app


if __name__ == "__main__":
    create_app().run()

from flask import Flask, request, render_template, g
import sqlite3
import os

app = Flask(__name__)
DATABASE = os.path.join(os.path.abspath(os.path.dirname(__file__)), "items.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            category TEXT
        )
        """
    )
    db.commit()

    count = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    if count == 0:
        sample_items = [
            ("Laptop", "Portable computer for work and study", "Electronics"),
            ("Desk", "Wooden work surface with storage", "Furniture"),
            ("Coffee Maker", "Brews coffee quickly", "Kitchen"),
            ("Headphones", "Wireless over-ear headphones", "Electronics"),
            ("Notebook", "Paper notebook for writing", "Office"),
        ]
        db.executemany(
            "INSERT INTO items (name, description, category) VALUES (?, ?, ?)",
            sample_items,
        )
        db.commit()

    db.close()


def search_items(query):
    query = (query or "").strip().lower()
    db = get_db()
    items = db.execute("SELECT * FROM items ORDER BY name").fetchall()

    if not query:
        return items

    results = []
    for item in items:
        name = (item["name"] or "").lower()
        description = (item["description"] or "").lower()
        category = (item["category"] or "").lower()

        if query in name or query in description or query in category:
            results.append(item)

    return results


@app.route("/", methods=["GET"])
def index():
    items = search_items("")
    return render_template("index.html", items=items, query="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    items = search_items(query)
    return render_template("search.html", items=items, query=query)


init_db()


if __name__ == "__main__":
    app.run(debug=True)

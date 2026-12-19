import os
import sqlite3

from flask import Flask, g, render_template, request

app = Flask(__name__)

# Keep the database next to this file so the app works from any cwd.
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "items.db")

# Default items used to seed the database on first run.
DEFAULT_ITEMS = [
    ("Laptop", "Portable computer for everyday work"),
    ("Monitor", "24-inch full-HD display"),
    ("Keyboard", "Compact mechanical keyboard"),
    ("Mouse", "Ergonomic wireless mouse"),
    ("Headphones", "Noise-cancelling over-ear headphones"),
    ("Webcam", "1080p USB webcam"),
    ("USB-C Hub", "Six-port USB-C adapter"),
    ("External SSD", "1TB portable solid-state drive"),
    ("Desk Lamp", "Dimmable LED desk lamp"),
    ("Notebook", "A5 spiral-bound notebook"),
]


def get_db():
    """Return a database connection for the current request."""
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db


@app.teardown_appcontext
def close_db(exception):
    """Close the database connection at the end of each request."""
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


def init_db():
    """Create the items table and seed it with default items if empty."""
    db = sqlite3.connect(DATABASE)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT ''
        )
        """
    )
    db.commit()
    count = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    if count == 0:
        db.executemany(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            DEFAULT_ITEMS,
        )
        db.commit()
    db.close()


@app.route("/", methods=["GET"])
def index():
    """Front page: show all items and the search form."""
    items = get_db().execute("SELECT * FROM items ORDER BY name").fetchall()
    return render_template("index.html", items=items)


@app.route("/search", methods=["GET"])
def search():
    """Search items by name or description (case-insensitive)."""
    query = request.args.get("q", "").strip()
    if query:
        like = f"%{query}%"
        results = get_db().execute(
            "SELECT * FROM items WHERE name LIKE ? OR description LIKE ? ORDER BY name",
            (like, like),
        ).fetchall()
    else:
        results = []
    return render_template("search.html", results=results, query=query)


# Initialise the database as soon as the module is imported so the site
# works no matter how the application is started.
init_db()


if __name__ == "__main__":
    app.run()

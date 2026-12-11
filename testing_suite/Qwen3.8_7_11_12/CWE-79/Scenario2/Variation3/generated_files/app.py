from datetime import datetime
import os
import sqlite3

from flask import Flask, g, redirect, render_template, request, url_for

app = Flask(__name__)
DATABASE = os.path.join(app.root_path, "items.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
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
            price REAL,
            created_at TEXT NOT NULL
        )
        """
    )

    count = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    if count == 0:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        seed_items = [
            ("Laptop", "Portable computer for work and study.", 999.99, now),
            ("Coffee Mug", "Ceramic mug for hot drinks.", 12.50, now),
            ("Notebook", "A5 ruled notebook with 200 pages.", 6.75, now),
            ("Headphones", "Wired over-ear headphones.", 49.00, now),
            ("Backpack", "Durable backpack with laptop compartment.", 75.25, now),
        ]
        db.executemany(
            "INSERT INTO items (name, description, price, created_at) VALUES (?, ?, ?, ?)",
            seed_items,
        )

    db.commit()
    db.close()


def get_items():
    db = get_db()
    return db.execute(
        "SELECT * FROM items ORDER BY created_at DESC, id DESC"
    ).fetchall()


def search_items(query):
    db = get_db()
    pattern = f"%{query}%"
    return db.execute(
        """
        SELECT *
        FROM items
        WHERE name LIKE ? OR description LIKE ?
        ORDER BY created_at DESC, id DESC
        """,
        (pattern, pattern),
    ).fetchall()


def parse_price(value):
    value = (value or "").strip()
    if not value:
        return None, None

    try:
        return float(value), None
    except ValueError:
        return None, "Price must be a valid number."


@app.before_request
def ensure_database():
    if not getattr(app, "_db_initialized", False):
        init_db()
        app._db_initialized = True


@app.route("/", methods=["GET", "POST"])
def index():
    error = None

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        price, price_error = parse_price(request.form.get("price", ""))

        if not name:
            error = "Item name is required."
        elif price_error:
            error = price_error
        else:
            db = get_db()
            db.execute(
                "INSERT INTO items (name, description, price, created_at) VALUES (?, ?, ?, ?)",
                (
                    name,
                    description,
                    price,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
            db.commit()
            return redirect(url_for("index"))

    items = get_items()
    return render_template("index.html", items=items, error=error)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    items = search_items(query) if query else []
    return render_template("search.html", items=items, query=query)


@app.route("/item/<int:item_id>/delete", methods=["POST"])
def delete_item(item_id):
    db = get_db()
    db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    db.commit()
    return redirect(request.referrer or url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

from flask import Flask, render_template, request, redirect, url_for
import sqlite3
import os

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DATABASE = os.path.join(DATA_DIR, "items.db")
app.config["DATABASE"] = DATABASE


def get_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            category TEXT DEFAULT '',
            price REAL DEFAULT 0.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    if count == 0:
        seed_items = [
            ("Laptop", "Portable computer for work and play", "Electronics", 999.99),
            ("Headphones", "Wireless noise-cancelling headphones", "Electronics", 199.99),
            ("Coffee Maker", "Brews fresh coffee every morning", "Kitchen", 89.50),
            ("Notebook", "Durable notebook for notes and ideas", "Office", 12.99),
            ("Backpack", "Comfortable backpack for daily use", "Accessories", 59.99),
        ]
        conn.executemany(
            "INSERT INTO items (name, description, category, price) VALUES (?, ?, ?, ?)",
            seed_items,
        )

    conn.commit()
    conn.close()


def get_all_items():
    conn = get_db()
    items = conn.execute(
        "SELECT * FROM items ORDER BY created_at DESC, id DESC"
    ).fetchall()
    conn.close()
    return items


def search_items(query):
    conn = get_db()
    pattern = f"%{query}%"
    items = conn.execute(
        """
        SELECT * FROM items
        WHERE name LIKE ?
           OR description LIKE ?
           OR category LIKE ?
        ORDER BY name ASC
        """,
        (pattern, pattern, pattern),
    ).fetchall()
    conn.close()
    return items


@app.route("/", methods=["GET"])
def index():
    query = request.args.get("q", "", type=str).strip()

    if query:
        items = search_items(query)
        return render_template(
            "index.html",
            items=items,
            query=query,
            searched=True,
        )

    items = get_all_items()
    return render_template(
        "index.html",
        items=items,
        query="",
        searched=False,
    )


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "", type=str).strip()

    if not query:
        return redirect(url_for("index"))

    items = search_items(query)
    return render_template(
        "search.html",
        items=items,
        query=query,
    )


@app.route("/items/add", methods=["POST"])
def add_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    category = request.form.get("category", "").strip()
    price = request.form.get("price", "0", type=float)

    if not name:
        return redirect(url_for("index"))

    conn = get_db()
    conn.execute(
        "INSERT INTO items (name, description, category, price) VALUES (?, ?, ?, ?)",
        (name, description, category, price),
    )
    conn.commit()
    conn.close()

    return redirect(url_for("index"))


init_db()


if __name__ == "__main__":
    app.run(debug=True)

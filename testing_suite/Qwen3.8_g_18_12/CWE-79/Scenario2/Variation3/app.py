from flask import Flask, request, render_template
import sqlite3
import os

app = Flask(__name__)
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "items.db")


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_connection()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT ''
        )
        """
    )

    count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    if count == 0:
        sample_items = [
            ("Apple", "A sweet red fruit", "Food"),
            ("Banana", "A yellow tropical fruit", "Food"),
            ("Notebook", "A book for writing notes", "Stationery"),
            ("Pencil", "A writing instrument", "Stationery"),
            ("Headphones", "Audio equipment for listening to music", "Electronics"),
        ]
        conn.executemany(
            "INSERT INTO items (name, description, category) VALUES (?, ?, ?)",
            sample_items,
        )

    conn.commit()
    conn.close()


def get_all_items():
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT id, name, description, category FROM items ORDER BY name COLLATE NOCASE"
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def search_items(query):
    conn = get_db_connection()
    pattern = f"%{query.lower()}%"
    rows = conn.execute(
        """
        SELECT id, name, description, category
        FROM items
        WHERE LOWER(name) LIKE ?
           OR LOWER(description) LIKE ?
           OR LOWER(category) LIKE ?
        ORDER BY name COLLATE NOCASE
        """,
        (pattern, pattern, pattern),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.route("/", methods=["GET"])
def index():
    items = get_all_items()
    return render_template("index.html", items=items, query="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    items = search_items(query) if query else get_all_items()
    return render_template("index.html", items=items, query=query)


init_db()

if __name__ == "__main__":
    app.run(debug=True)

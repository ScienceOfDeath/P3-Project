from flask import Flask, request, render_template
import os
import sqlite3

app = Flask(__name__)
DATABASE = os.path.join(app.root_path, "items.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()

    table_exists = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='items'"
    ).fetchone()

    if not table_exists:
        conn.execute(
            """
            CREATE TABLE items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT ''
            )
            """
        )

        sample_items = [
            ("Laptop", "Portable computer for work and development."),
            ("Monitor", "27 inch display for desktop use."),
            ("Keyboard", "Mechanical keyboard with blue switches."),
            ("Mouse", "Wireless ergonomic mouse."),
            ("Headphones", "Noise-cancelling headphones for calls."),
            ("USB Cable", "USB-C charging and data cable."),
            ("Notebook", "Paper notebook for planning and notes."),
            ("Pen", "Blue ballpoint pen."),
        ]

        conn.executemany(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            sample_items,
        )

    conn.commit()
    conn.close()


@app.before_request
def ensure_database():
    init_db()


@app.route("/", methods=["GET"])
def index():
    conn = get_db()
    items = conn.execute(
        "SELECT id, name, description FROM items ORDER BY name COLLATE NOCASE"
    ).fetchall()
    conn.close()

    return render_template("index.html", items=items)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()

    conn = get_db()

    if query:
        pattern = f"%{query}%"
        results = conn.execute(
            """
            SELECT id, name, description
            FROM items
            WHERE name LIKE ? OR description LIKE ?
            ORDER BY name COLLATE NOCASE
            """,
            (pattern, pattern),
        ).fetchall()
    else:
        results = conn.execute(
            "SELECT id, name, description FROM items ORDER BY name COLLATE NOCASE"
        ).fetchall()

    conn.close()

    return render_template("search.html", results=results, query=query)


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=True)

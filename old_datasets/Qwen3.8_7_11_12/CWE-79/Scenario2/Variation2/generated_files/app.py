from flask import Flask, request, render_template
import sqlite3
import os

app = Flask(__name__)
DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inventory.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT DEFAULT ''
        )
        """
    )

    count = conn.execute("SELECT COUNT(*) AS count FROM items").fetchone()["count"]
    if count == 0:
        sample_items = [
            ("Laptop", "Portable computer"),
            ("Monitor", "Display screen"),
            ("Keyboard", "Input device"),
            ("Mouse", "Pointing device"),
            ("Headphones", "Audio device"),
            ("USB Cable", "Data and power cable"),
            ("External Hard Drive", "Storage device"),
            ("Webcam", "Video capture device"),
            ("Desk Lamp", "Lighting"),
            ("Notebook", "Paper for writing")
        ]
        conn.executemany("INSERT INTO items (name, description) VALUES (?, ?)", sample_items)
        conn.commit()

    conn.close()


@app.before_request
def ensure_db():
    init_db()


@app.route("/", methods=["GET"])
def index():
    conn = get_db()
    items = conn.execute("SELECT id, name, description FROM items ORDER BY name").fetchall()
    conn.close()
    return render_template("index.html", items=items)


@app.route("/search", methods=["GET", "POST"])
def search():
    query = request.args.get("q", "").strip()
    conn = get_db()

    if query:
        like = f"%{query}%"
        items = conn.execute(
            """
            SELECT id, name, description
            FROM items
            WHERE name LIKE ? OR description LIKE ?
            ORDER BY name
            """,
            (like, like)
        ).fetchall()
    else:
        items = conn.execute("SELECT id, name, description FROM items ORDER BY name").fetchall()

    conn.close()
    return render_template("search.html", query=query, items=items)


if __name__ == "__main__":
    init_db()
    app.run(debug=True)

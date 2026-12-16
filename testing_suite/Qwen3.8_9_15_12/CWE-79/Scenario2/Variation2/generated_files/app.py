from flask import Flask, request, render_template, redirect, url_for
import sqlite3
import os

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "items.db")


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

    cursor = conn.execute("SELECT COUNT(*) AS count FROM items")
    count = cursor.fetchone()["count"]

    if count == 0:
        sample_items = [
            ("Widget", "A standard widget used in many projects"),
            ("Gadget", "A small electronic gadget"),
            ("Hammer", "A tool for driving nails"),
            ("Screwdriver", "A tool for turning screws"),
            ("Notebook", "A paper notebook for writing notes"),
            ("Laptop", "A portable computer"),
            ("Monitor", "A display screen for computers"),
            ("Keyboard", "An input device for typing"),
            ("Mouse", "A pointing device for computers"),
            ("Backpack", "A bag carried on the back"),
        ]
        conn.executemany(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            sample_items
        )

    conn.commit()
    conn.close()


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
            (pattern, pattern)
        ).fetchall()
    else:
        results = conn.execute(
            "SELECT id, name, description FROM items ORDER BY name COLLATE NOCASE"
        ).fetchall()
    conn.close()

    return render_template("search.html", results=results, query=query)


@app.route("/add", methods=["POST"])
def add_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()

    if name:
        conn = get_db()
        conn.execute(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            (name, description)
        )
        conn.commit()
        conn.close()

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

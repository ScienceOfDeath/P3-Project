from flask import Flask, request, render_template
import sqlite3
import os

app = Flask(__name__)
DATABASE = os.path.join(app.root_path, "inventory.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = sqlite3.connect(DATABASE)
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL
        )
        """
    )

    cur.execute("SELECT COUNT(*) FROM items")
    count = cur.fetchone()[0]

    if count == 0:
        sample_items = [
            "Apple",
            "Banana",
            "Carrot",
            "Desk",
            "Laptop",
            "Monitor",
            "Notebook",
            "Pen",
        ]
        cur.executemany("INSERT INTO items (name) VALUES (?)", [(item,) for item in sample_items])

    conn.commit()
    conn.close()


init_db()


@app.route("/", methods=["GET"])
def index():
    conn = get_db()
    items = [row["name"] for row in conn.execute("SELECT name FROM items ORDER BY name").fetchall()]
    conn.close()
    return render_template("index.html", items=items)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    conn = get_db()

    if query:
        pattern = f"%{query}%"
        results = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM items WHERE lower(name) LIKE lower(?) ORDER BY name",
                (pattern,),
            ).fetchall()
        ]
    else:
        results = [row["name"] for row in conn.execute("SELECT name FROM items ORDER BY name").fetchall()]

    conn.close()
    return render_template("search.html", results=results, query=query)


if __name__ == "__main__":
    app.run(debug=True)

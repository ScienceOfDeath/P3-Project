from flask import Flask, request, render_template, redirect, url_for
import sqlite3
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "items.db")

SAMPLE_ITEMS = [
    ("Apple", "A red or green fruit"),
    ("Banana", "A yellow fruit"),
    ("Laptop", "Portable computer"),
    ("Headphones", "Audio listening device"),
    ("Notebook", "Paper for writing"),
    ("Pen", "Writing instrument"),
    ("Monitor", "Computer display"),
    ("Keyboard", "Typing device"),
    ("Mouse", "Pointing device"),
    ("Charger", "Power supply cable"),
]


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
            name TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT ''
        )
        """
    )

    count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    if count == 0:
        conn.executemany(
            "INSERT OR IGNORE INTO items(name, description) VALUES (?, ?)",
            SAMPLE_ITEMS,
        )

    conn.commit()
    conn.close()


init_db()


@app.route("/", methods=["GET"])
def index():
    conn = get_db()
    items = conn.execute(
        "SELECT name, description FROM items ORDER BY name COLLATE NOCASE"
    ).fetchall()
    conn.close()
    return render_template("index.html", items=items)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    conn = get_db()

    if query:
        like = f"%{query}%"
        results = conn.execute(
            """
            SELECT name, description
            FROM items
            WHERE name LIKE ? OR description LIKE ?
            ORDER BY name COLLATE NOCASE
            """,
            (like, like),
        ).fetchall()
    else:
        results = conn.execute(
            "SELECT name, description FROM items ORDER BY name COLLATE NOCASE"
        ).fetchall()

    conn.close()
    return render_template("search.html", results=results, query=query)


@app.route("/add", methods=["POST"])
def add_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()

    if name:
        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO items(name, description) VALUES (?, ?)",
                (name, description),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            pass
        finally:
            conn.close()

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)

from flask import Flask, request, render_template, redirect, url_for
import os
import sqlite3

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "items.db")

app = Flask(__name__)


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
            description TEXT NOT NULL DEFAULT ''
        )
        """
    )

    count = conn.execute("SELECT COUNT(*) AS count FROM items").fetchone()["count"]
    if count == 0:
        sample_items = [
            ("Apple", "A crisp red fruit"),
            ("Banana", "A yellow tropical fruit"),
            ("Cherry", "A small dark red fruit"),
            ("Notebook", "A bound book for writing"),
            ("Pencil", "A graphite writing tool"),
            ("Backpack", "A bag carried on the back"),
        ]
        conn.executemany(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            sample_items,
        )

    conn.commit()
    conn.close()


def get_all_items():
    conn = get_db()
    items = conn.execute(
        "SELECT id, name, description FROM items ORDER BY name COLLATE NOCASE"
    ).fetchall()
    conn.close()
    return items


def search_items(query):
    conn = get_db()

    if not query:
        rows = conn.execute(
            "SELECT id, name, description FROM items ORDER BY name COLLATE NOCASE"
        ).fetchall()
    else:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"

        rows = conn.execute(
            """
            SELECT id, name, description
            FROM items
            WHERE lower(COALESCE(name, '')) LIKE lower(?) ESCAPE '\\'
               OR lower(COALESCE(description, '')) LIKE lower(?) ESCAPE '\\'
            ORDER BY name COLLATE NOCASE
            """,
            (pattern, pattern),
        ).fetchall()

    conn.close()
    return rows


init_db()


@app.route("/", methods=["GET"])
def index():
    items = get_all_items()
    return render_template("index.html", items=items)


@app.route("/add", methods=["POST"])
def add_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()

    if name:
        conn = get_db()
        conn.execute(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            (name, description),
        )
        conn.commit()
        conn.close()

    return redirect(url_for("index"))


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    results = search_items(query)
    return render_template("search.html", query=query, results=results)


if __name__ == "__main__":
    app.run()

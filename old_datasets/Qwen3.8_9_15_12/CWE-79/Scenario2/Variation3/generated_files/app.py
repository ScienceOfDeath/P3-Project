from flask import Flask, request, render_template, redirect, url_for
import sqlite3
import os

app = Flask(__name__)
DATABASE = os.path.join(os.path.abspath(os.path.dirname(__file__)), "items.db")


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
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cur = conn.execute("SELECT COUNT(*) AS count FROM items")
    if cur.fetchone()["count"] == 0:
        sample_items = [
            ("Laptop", "Portable computer for work and study."),
            ("Headphones", "Wireless noise-cancelling headphones."),
            ("Notebook", "A5 dotted notebook for planning."),
            ("Coffee Mug", "Ceramic mug with a comfortable handle."),
            ("Desk Lamp", "Adjustable LED lamp with warm light."),
        ]
        conn.executemany(
            "INSERT INTO items (name, description) VALUES (?, ?)",
            sample_items,
        )

    conn.commit()
    conn.close()


init_db()


@app.route("/", methods=["GET"])
def index():
    conn = get_db()
    items = conn.execute("SELECT * FROM items ORDER BY id DESC").fetchall()
    conn.close()
    return render_template("index.html", items=items, query="", error="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()

    conn = get_db()
    if query:
        like = f"%{query}%"
        items = conn.execute(
            "SELECT * FROM items WHERE name LIKE ? OR description LIKE ? ORDER BY id DESC",
            (like, like),
        ).fetchall()
    else:
        items = conn.execute("SELECT * FROM items ORDER BY id DESC").fetchall()
    conn.close()

    return render_template("index.html", items=items, query=query, error="")


@app.route("/add", methods=["POST"])
def add_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()

    if not name:
        conn = get_db()
        items = conn.execute("SELECT * FROM items ORDER BY id DESC").fetchall()
        conn.close()
        return render_template(
            "index.html",
            items=items,
            query="",
            error="Item name is required.",
        )

    conn = get_db()
    conn.execute(
        "INSERT INTO items (name, description) VALUES (?, ?)",
        (name, description),
    )
    conn.commit()
    conn.close()

    return redirect(url_for("index"))


@app.route("/delete/<int:item_id>", methods=["POST"])
def delete_item(item_id):
    conn = get_db()
    conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)

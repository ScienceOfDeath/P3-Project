import os
import sqlite3
from flask import Flask, request, render_template
from markupsafe import Markup

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "items.db")


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE)")
        for name in ("Network Switch", "Hardware Security Module", "Patch Cable", "Rackmount Server"):
            conn.execute("INSERT OR IGNORE INTO items (name) VALUES (?)", (name,))


init_db()


def fetch_items(q=""):
    with sqlite3.connect(DB_PATH) as conn:
        if q:
            rows = conn.execute("SELECT name FROM items WHERE name LIKE ?", (f"%{q}%",)).fetchall()
        else:
            rows = conn.execute("SELECT name FROM items").fetchall()
    return [r[0] for r in rows]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=fetch_items(), query_html="", raw_query="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "")
    items = fetch_items(query)
    # Vulnerable CWE-79: unsanitized user query wrapped in Markup and also rendered via | safe
    query_html = Markup(f"Search Results for: {query}")
    return render_template("index.html", items=items, query_html=query_html, raw_query=query)


if __name__ == "__main__":
    app.run()

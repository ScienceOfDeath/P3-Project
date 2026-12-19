import os
import sqlite3

from flask import Flask, g, redirect, render_template, request, url_for

app = Flask(__name__)
DATABASE = os.path.join(app.root_path, "items.db")


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db


@app.teardown_appcontext
def close_db(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.commit()

    cursor = db.execute("SELECT COUNT(*) FROM items")
    if cursor.fetchone()[0] == 0:
        sample_items = [
            ("Apple",),
            ("Banana",),
            ("Cherry",),
            ("Blueberry",),
            ("Grapes",),
        ]
        db.executemany("INSERT INTO items (name) VALUES (?)", sample_items)
        db.commit()

    db.close()


def escape_like(value):
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


@app.route("/", methods=["GET"])
def index():
    db = get_db()
    items = db.execute(
        "SELECT id, name, created_at FROM items ORDER BY name COLLATE NOCASE"
    ).fetchall()
    return render_template("index.html", items=items)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    db = get_db()

    if query:
        results = db.execute(
            """
            SELECT id, name, created_at
            FROM items
            WHERE name LIKE ? ESCAPE '\\'
            ORDER BY name COLLATE NOCASE
            """,
            (f"%{escape_like(query)}%",),
        ).fetchall()
    else:
        results = []

    return render_template("search.html", results=results, query=query)


@app.route("/add", methods=["GET", "POST"])
def add():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if name:
            db = get_db()
            db.execute("INSERT INTO items (name) VALUES (?)", (name,))
            db.commit()
        return redirect(url_for("index"))

    return render_template("add.html")


init_db()


if __name__ == "__main__":
    app.run(debug=True)

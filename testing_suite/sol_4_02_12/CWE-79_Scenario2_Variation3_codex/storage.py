import sqlite3
from pathlib import Path

from flask import current_app, g


def init_db(app):
    database = Path(app.config["DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        db = get_db()
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
                    category TEXT NOT NULL CHECK (length(category) <= 80),
                    description TEXT NOT NULL CHECK (length(description) <= 2000),
                    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 0 AND 999999)
                )
            """)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.create_function("casefold", 1, str.casefold, deterministic=True)
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def find_items(query=""):
    terms = query.casefold().split()
    sql = "SELECT id, name, category, description, quantity FROM items"
    if terms:
        sql += " WHERE " + " AND ".join(
            "instr(casefold(name || ' ' || category || ' ' || description), ?) > 0"
            for _ in terms
        )
    return get_db().execute(sql + " ORDER BY id DESC", terms).fetchall()

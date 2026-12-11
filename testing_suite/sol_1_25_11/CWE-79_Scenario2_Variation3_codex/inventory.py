import sqlite3
from pathlib import Path

from flask import current_app, g


SAMPLE_ITEMS = (
    ("AA batteries", "Electronics", "Utility drawer", 12, "Rechargeable batteries"),
    ("Cable organizer", "Electronics", "Office cabinet", 3, "Velcro cable wraps"),
    ("Camping lantern", "Outdoor", "Garage shelf", 2, "USB-rechargeable lanterns"),
    ("First aid kit", "Household", "Hall closet", 1, "Travel-size emergency kit"),
    ("Packing tape", "Supplies", "Utility drawer", 4, "Clear tape rolls"),
    ("Precision screwdriver set", "Tools", "Garage shelf", 1, "Case with interchangeable bits"),
)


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


def init_app(app):
    app.teardown_appcontext(close_db)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)

    with app.app_context():
        db = get_db()
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                db.execute("""
                    CREATE TABLE items (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
                        category TEXT NOT NULL CHECK (length(category) <= 60),
                        location TEXT NOT NULL CHECK (length(location) <= 80),
                        quantity INTEGER NOT NULL CHECK (quantity BETWEEN 0 AND 999999),
                        description TEXT NOT NULL CHECK (length(description) <= 500)
                    )
                """)
                if app.config["SEED_SAMPLE_ITEMS"]:
                    db.executemany(
                        "INSERT INTO items (name, category, location, quantity, description) "
                        "VALUES (?, ?, ?, ?, ?)",
                        SAMPLE_ITEMS,
                    )
                db.execute("PRAGMA user_version = 1")


def inventory_snapshot(query):
    db = get_db()
    term = query.casefold()
    with db:
        db.execute("BEGIN")
        items = db.execute("""
            SELECT * FROM items
            WHERE :term = '' OR instr(casefold(name), :term) > 0
                OR instr(casefold(category), :term) > 0
                OR instr(casefold(location), :term) > 0
                OR instr(casefold(description), :term) > 0
            ORDER BY casefold(name), id
        """, {"term": term}).fetchall()
        totals = db.execute("""
            SELECT count(*) AS items, coalesce(sum(quantity), 0) AS units,
                   count(DISTINCT nullif(casefold(location), '')) AS locations
            FROM items
        """).fetchone()
    return items, totals


def get_item(item_id):
    return get_db().execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()


def save_item(values, item_id=None):
    db = get_db()
    with db:
        if item_id is None:
            db.execute("""
                INSERT INTO items (name, category, location, quantity, description)
                VALUES (:name, :category, :location, :quantity, :description)
            """, values)
            return True
        updated = db.execute("""
            UPDATE items
            SET name = :name, category = :category, location = :location,
                quantity = :quantity, description = :description
            WHERE id = :id
        """, {**values, "id": item_id})
        return updated.rowcount == 1


def delete_item(item_id):
    db = get_db()
    with db:
        deleted = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        return deleted.rowcount == 1

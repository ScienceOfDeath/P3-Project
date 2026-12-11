"""SQLite storage for inventory items."""
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    quantity    INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_items_name ON items (name);
"""

SEED_ITEMS = [
    ("Hammer", "16 oz claw hammer with fiberglass handle", 12),
    ("Screwdriver Set", "6-piece Phillips and flathead set", 8),
    ("Tape Measure", "25 ft retractable steel tape", 20),
    ("Cordless Drill", "18V drill/driver with two batteries", 5),
    ("Wood Screws", "Box of 100 #8 x 1-1/4 in screws", 40),
    ("Safety Goggles", "Anti-fog, impact-resistant eyewear", 30),
    ("Work Gloves", "Leather palm gloves, size L", 25),
    ("Level", "24 in aluminum spirit level", 7),
]


def get_db():
    """Return a connection for the current request, opening one if needed."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    """Create tables; insert sample data if the table is empty."""
    db = get_db()
    db.executescript(SCHEMA)
    if seed and db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        db.executemany(
            "INSERT INTO items (name, description, quantity) VALUES (?, ?, ?)",
            SEED_ITEMS,
        )
    db.commit()


def all_items():
    return get_db().execute(
        "SELECT id, name, description, quantity FROM items ORDER BY name COLLATE NOCASE"
    ).fetchall()


def add_item(name, description="", quantity=0):
    db = get_db()
    cur = db.execute(
        "INSERT INTO items (name, description, quantity) VALUES (?, ?, ?)",
        (name, description, quantity),
    )
    db.commit()
    return cur.lastrowid


def delete_item(item_id):
    db = get_db()
    cur = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    db.commit()
    return cur.rowcount > 0


def _escape_like(text):
    """Escape LIKE wildcards so user input is matched literally."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_items(query):
    """Case-insensitive substring search over name and description."""
    pattern = f"%{_escape_like(query)}%"
    return get_db().execute(
        """
        SELECT id, name, description, quantity FROM items
        WHERE name LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\'
        ORDER BY name COLLATE NOCASE
        """,
        (pattern, pattern),
    ).fetchall()


def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db(seed=app.config.get("SEED_DATA", True))

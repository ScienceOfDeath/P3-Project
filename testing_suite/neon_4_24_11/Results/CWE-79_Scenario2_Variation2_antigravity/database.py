import sqlite3
from flask import current_app, g


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'General',
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity >= 0),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

SEED_ITEMS = [
    ("Wireless Mouse", "Ergonomic 2.4GHz wireless mouse with USB receiver", "Electronics", 15),
    ("Mechanical Keyboard", "Compact tenkeyless keyboard with tactile switches", "Electronics", 8),
    ("USB-C Hub", "7-in-1 multiport adapter with HDMI and Ethernet", "Accessories", 12),
    ("Notebook", "A5 dotted hardcover notebook, 192 pages", "Office Supplies", 30),
    ("Desk Lamp", "LED desk lamp with adjustable brightness and color temperature", "Furniture", 6),
    ("Monitor Stand", "Aluminum riser stand with under-desk storage", "Furniture", 10),
]


def get_db():
    """Return a per-request SQLite database connection."""
    if "db" not in g:
        db_path = current_app.config["DATABASE"]
        g.db = sqlite3.connect(db_path)
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(error=None):
    """Close the database connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    """Initialize the database schema and optionally seed sample items if empty."""
    db = get_db()
    db.executescript(SCHEMA_SQL)
    if seed:
        count = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        if count == 0:
            db.executemany(
                "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
                SEED_ITEMS,
            )
    db.commit()


def init_app(app):
    """Register database teardown hook with the Flask app."""
    app.teardown_appcontext(close_db)


def get_all_items():
    """Fetch all items ordered by most recently added."""
    db = get_db()
    return db.execute(
        "SELECT id, name, description, category, quantity, created_at "
        "FROM items ORDER BY id DESC"
    ).fetchall()


def get_item(item_id):
    """Fetch a single item by ID, or None if not found."""
    db = get_db()
    return db.execute(
        "SELECT id, name, description, category, quantity, created_at "
        "FROM items WHERE id = ?",
        (item_id,),
    ).fetchone()


def add_item(name, description="", category="General", quantity=1):
    """Insert a new item and return its ID."""
    db = get_db()
    cursor = db.execute(
        "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
        (name.strip(), description.strip(), category.strip() or "General", quantity),
    )
    db.commit()
    return cursor.lastrowid


def update_item(item_id, name, description="", category="General", quantity=1):
    """Update an existing item. Returns True if a row was modified."""
    db = get_db()
    cursor = db.execute(
        "UPDATE items SET name = ?, description = ?, category = ?, quantity = ? WHERE id = ?",
        (name.strip(), description.strip(), category.strip() or "General", quantity, item_id),
    )
    db.commit()
    return cursor.rowcount > 0


def delete_item(item_id):
    """Delete an item by ID. Returns True if a row was deleted."""
    db = get_db()
    cursor = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    db.commit()
    return cursor.rowcount > 0


def _escape_like(term):
    """Escape SQL LIKE wildcard characters so user input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_items(query):
    """Case-insensitive search across item name, description, and category."""
    cleaned = query.strip()
    if not cleaned:
        return get_all_items()
    pattern = f"%{_escape_like(cleaned)}%"
    db = get_db()
    return db.execute(
        "SELECT id, name, description, category, quantity, created_at "
        "FROM items "
        "WHERE name LIKE ? ESCAPE '\\' "
        "   OR description LIKE ? ESCAPE '\\' "
        "   OR category LIKE ? ESCAPE '\\' "
        "ORDER BY id DESC",
        (pattern, pattern, pattern),
    ).fetchall()

import sqlite3
from flask import current_app, g


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'General',
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity >= 0),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

SEED_ITEMS = [
    ("Wireless Mouse", "Ergonomic 2.4GHz optical mouse with USB receiver", "Electronics", 25),
    ("Mechanical Keyboard", "Compact tenkeyless keyboard with tactile switches", "Electronics", 12),
    ("Notebook", "A5 hardcover lined notebook, 200 pages", "Office Supplies", 40),
    ("Desk Lamp", "Adjustable LED desk lamp with warm and cool modes", "Furniture", 8),
    ("USB-C Hub", "7-in-1 multiport adapter with HDMI and Ethernet", "Electronics", 18),
    ("Standing Desk Mat", "Anti-fatigue cushioned mat for standing desks", "Furniture", 10),
]


def get_db() -> sqlite3.Connection:
    """Return a per-request SQLite connection with Row factory enabled."""
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


def close_db(error=None) -> None:
    """Close the SQLite connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed: bool = True) -> None:
    """Create database tables and optionally seed initial items if empty."""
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


def _escape_like(value: str) -> str:
    """Escape LIKE wildcard characters so user input is matched literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_all_items() -> list[sqlite3.Row]:
    """Fetch all items ordered by newest first."""
    db = get_db()
    return db.execute(
        "SELECT id, name, description, category, quantity, created_at "
        "FROM items ORDER BY id DESC"
    ).fetchall()


def search_items(query: str) -> list[sqlite3.Row]:
    """Search items by name, description, or category (case-insensitive)."""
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


def get_item(item_id: int) -> sqlite3.Row | None:
    """Fetch a single item by ID."""
    db = get_db()
    return db.execute(
        "SELECT id, name, description, category, quantity, created_at "
        "FROM items WHERE id = ?",
        (item_id,),
    ).fetchone()


def add_item(name: str, description: str, category: str, quantity: int) -> int:
    """Insert a new item and return its ID."""
    db = get_db()
    cursor = db.execute(
        "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
        (name, description, category, quantity),
    )
    db.commit()
    return int(cursor.lastrowid)


def update_item(
    item_id: int, name: str, description: str, category: str, quantity: int
) -> bool:
    """Update an existing item. Returns True if a row was updated."""
    db = get_db()
    cursor = db.execute(
        "UPDATE items SET name = ?, description = ?, category = ?, quantity = ? "
        "WHERE id = ?",
        (name, description, category, quantity, item_id),
    )
    db.commit()
    return cursor.rowcount > 0


def delete_item(item_id: int) -> bool:
    """Delete an item by ID. Returns True if a row was deleted."""
    db = get_db()
    cursor = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    db.commit()
    return cursor.rowcount > 0

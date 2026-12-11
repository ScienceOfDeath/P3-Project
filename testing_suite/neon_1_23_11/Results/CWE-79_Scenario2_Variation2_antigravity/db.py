import os
import sqlite3
from flask import current_app, g


DEFAULT_SEED_ITEMS = [
    ("Wireless Mouse", "Electronics", "Ergonomic 2.4GHz optical mouse with USB receiver", 25, 29.99),
    ("Mechanical Keyboard", "Electronics", "Compact TKL keyboard with tactile switches", 14, 89.50),
    ("USB-C Hub", "Accessories", "7-in-1 adapter with HDMI, USB 3.0, and PD charging", 32, 44.00),
    ("Standing Desk Mat", "Office", "Anti-fatigue cushioned floor mat for standing desks", 18, 39.95),
    ("Notebook Set", "Stationery", "Pack of 3 A5 dotted hardcover notebooks", 50, 16.50),
    ("LED Desk Lamp", "Office", "Dimmable lamp with adjustable color temperature", 11, 34.75),
]


def get_db():
    """Return a per-request SQLite3 database connection."""
    if "db" not in g:
        db_path = current_app.config["DATABASE"]
        db_dir = os.path.dirname(db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(e=None):
    """Close the per-request database connection if open."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    """Create database tables if they do not exist and optionally seed sample data."""
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'General',
            description TEXT NOT NULL DEFAULT '',
            quantity INTEGER NOT NULL DEFAULT 0 CHECK(quantity >= 0),
            price REAL NOT NULL DEFAULT 0.0 CHECK(price >= 0.0),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.commit()

    if seed:
        count = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        if count == 0:
            db.executemany(
                """
                INSERT INTO items (name, category, description, quantity, price)
                VALUES (?, ?, ?, ?, ?)
                """,
                DEFAULT_SEED_ITEMS,
            )
            db.commit()


def _escape_like(term):
    """Escape SQL LIKE wildcard characters so user input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_all_items(category=None):
    """Fetch all items, optionally filtered by exact category."""
    db = get_db()
    if category:
        return db.execute(
            """
            SELECT id, name, category, description, quantity, price, created_at
            FROM items
            WHERE LOWER(category) = LOWER(?)
            ORDER BY id DESC
            """,
            (category,),
        ).fetchall()
    return db.execute(
        """
        SELECT id, name, category, description, quantity, price, created_at
        FROM items
        ORDER BY id DESC
        """
    ).fetchall()


def get_item_by_id(item_id):
    """Fetch a single item by its primary key, or None if not found."""
    db = get_db()
    return db.execute(
        """
        SELECT id, name, category, description, quantity, price, created_at
        FROM items
        WHERE id = ?
        """,
        (item_id,),
    ).fetchone()


def get_categories():
    """Return a sorted list of distinct item categories."""
    db = get_db()
    rows = db.execute(
        "SELECT DISTINCT category FROM items ORDER BY LOWER(category) ASC"
    ).fetchall()
    return [row["category"] for row in rows]


def search_items(query, category=None):
    """Search items by name, category, or description using parameterized LIKE queries."""
    db = get_db()
    query = (query or "").strip()
    clauses = []
    params = []

    if query:
        pattern = f"%{_escape_like(query)}%"
        clauses.append(
            "(name LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern])

    if category:
        clauses.append("LOWER(category) = LOWER(?)")
        params.append(category.strip())

    sql = """
        SELECT id, name, category, description, quantity, price, created_at
        FROM items
    """
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC"

    return db.execute(sql, params).fetchall()


def create_item(name, category, description, quantity, price):
    """Insert a new item and return its ID."""
    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO items (name, category, description, quantity, price)
        VALUES (?, ?, ?, ?, ?)
        """,
        (name, category, description, quantity, price),
    )
    db.commit()
    return cursor.lastrowid


def update_item(item_id, name, category, description, quantity, price):
    """Update an existing item. Returns True if a row was updated."""
    db = get_db()
    cursor = db.execute(
        """
        UPDATE items
        SET name = ?, category = ?, description = ?, quantity = ?, price = ?
        WHERE id = ?
        """,
        (name, category, description, quantity, price, item_id),
    )
    db.commit()
    return cursor.rowcount > 0


def delete_item(item_id):
    """Delete an item by ID. Returns True if a row was deleted."""
    db = get_db()
    cursor = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    db.commit()
    return cursor.rowcount > 0

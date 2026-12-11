import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_ITEMS = [
    ("Wireless Mouse", "Ergonomic 2.4GHz optical mouse with USB receiver", "Electronics", 15),
    ("Mechanical Keyboard", "Compact tenkeyless keyboard with tactile switches", "Electronics", 8),
    ("USB-C Hub", "7-in-1 aluminum adapter with HDMI and Ethernet", "Accessories", 22),
    ("Notebook", "A5 dotted hardcover notebook, 160 pages", "Stationery", 40),
    ("Desk Lamp", "Adjustable LED desk lamp with warm and cool modes", "Office", 12),
]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK(length(trim(name)) > 0),
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'General',
    quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 0),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection configured with row access by column name."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: str | Path, seed: bool = True) -> None:
    """Create the items table and optionally seed initial items if empty."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        if seed:
            count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            if count == 0:
                conn.executemany(
                    """
                    INSERT INTO items (name, description, category, quantity)
                    VALUES (?, ?, ?, ?)
                    """,
                    DEFAULT_ITEMS,
                )
        conn.commit()
    finally:
        conn.close()


def _escape_like(term: str) -> str:
    """Escape SQLite LIKE wildcard characters so user input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return all items ordered by most recently added first."""
    rows = conn.execute(
        """
        SELECT id, name, description, category, quantity, created_at
        FROM items
        ORDER BY id DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def get_item(conn: sqlite3.Connection, item_id: int) -> dict[str, Any] | None:
    """Return a single item by ID, or None if not found."""
    row = conn.execute(
        """
        SELECT id, name, description, category, quantity, created_at
        FROM items
        WHERE id = ?
        """,
        (item_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def search_items(conn: sqlite3.Connection, query: str) -> list[dict[str, Any]]:
    """Search items case-insensitively across name, description, and category."""
    cleaned = query.strip()
    if not cleaned:
        return list_items(conn)

    pattern = f"%{_escape_like(cleaned)}%"
    rows = conn.execute(
        """
        SELECT id, name, description, category, quantity, created_at
        FROM items
        WHERE name LIKE ? ESCAPE '\\' COLLATE NOCASE
           OR description LIKE ? ESCAPE '\\' COLLATE NOCASE
           OR category LIKE ? ESCAPE '\\' COLLATE NOCASE
        ORDER BY id DESC
        """,
        (pattern, pattern, pattern),
    ).fetchall()
    return [dict(row) for row in rows]


def create_item(
    conn: sqlite3.Connection,
    name: str,
    description: str = "",
    category: str = "General",
    quantity: int = 1,
) -> int:
    """Insert a new item and return its new row ID."""
    cursor = conn.execute(
        """
        INSERT INTO items (name, description, category, quantity)
        VALUES (?, ?, ?, ?)
        """,
        (name.strip(), description.strip(), category.strip() or "General", quantity),
    )
    conn.commit()
    return int(cursor.lastrowid)


def update_item(
    conn: sqlite3.Connection,
    item_id: int,
    name: str,
    description: str = "",
    category: str = "General",
    quantity: int = 1,
) -> bool:
    """Update an existing item. Returns True if a row was updated."""
    cursor = conn.execute(
        """
        UPDATE items
        SET name = ?, description = ?, category = ?, quantity = ?
        WHERE id = ?
        """,
        (name.strip(), description.strip(), category.strip() or "General", quantity, item_id),
    )
    conn.commit()
    return cursor.rowcount > 0


def delete_item(conn: sqlite3.Connection, item_id: int) -> bool:
    """Delete an item by ID. Returns True if a row was deleted."""
    cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()
    return cursor.rowcount > 0

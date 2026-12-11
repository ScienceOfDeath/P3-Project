"""SQLite-backed storage layer for items."""

from __future__ import annotations

from contextlib import contextmanager
import math
import sqlite3
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "items.db"

SAMPLE_ITEMS: list[dict[str, Any]] = [
    {
        "name": "Wireless Mechanical Keyboard",
        "category": "Electronics",
        "description": "Compact 75% mechanical keyboard with hot-swappable tactile switches and USB-C charging.",
        "price": 119.99,
        "quantity": 14,
    },
    {
        "name": "Ergonomic Desk Lamp",
        "category": "Home Office",
        "description": "Adjustable LED desk lamp with warm-to-cool color temperature presets and anti-glare diffuser.",
        "price": 49.50,
        "quantity": 23,
    },
    {
        "name": "Insulated Stainless Water Bottle",
        "category": "Outdoors",
        "description": "Double-wall vacuum insulated 750ml bottle that keeps drinks cold for 24 hours.",
        "price": 28.00,
        "quantity": 42,
    },
    {
        "name": "Noise-Canceling Headphones",
        "category": "Electronics",
        "description": "Over-ear wireless headphones with active noise cancellation and 30-hour battery life.",
        "price": 249.00,
        "quantity": 8,
    },
    {
        "name": "Ceramic Pour-Over Coffee Dripper",
        "category": "Kitchen",
        "description": "Ribbed ceramic V60-style coffee dripper for clean, balanced manual brewing.",
        "price": 24.95,
        "quantity": 19,
    },
    {
        "name": "Canvas Tool Roll Organizer",
        "category": "Workshop",
        "description": "Heavy-duty waxed canvas roll with 12 stitched pockets for wrenches and screwdrivers.",
        "price": 36.00,
        "quantity": 11,
    },
]

SORT_CLAUSES: dict[str, str] = {
    "newest": "created_at DESC, id DESC",
    "name_asc": "LOWER(name) ASC, id ASC",
    "price_asc": "price ASC, id ASC",
    "price_desc": "price DESC, id DESC",
}


@contextmanager
def get_connection(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with Row factory enabled and close it on exit."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | Path = DEFAULT_DB_PATH, seed: bool = True) -> None:
    """Create the items table if needed and optionally seed starter data."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                price REAL NOT NULL DEFAULT 0.0 CHECK (price >= 0),
                quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_category ON items (category)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_name ON items (name)"
        )
        if seed:
            row = conn.execute("SELECT COUNT(*) AS count FROM items").fetchone()
            if row["count"] == 0:
                conn.executemany(
                    """
                    INSERT INTO items (name, category, description, price, quantity)
                    VALUES (:name, :category, :description, :price, :quantity)
                    """,
                    SAMPLE_ITEMS,
                )
        conn.commit()


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def _escape_like(value: str) -> str:
    """Escape SQL LIKE wildcard characters so user input matches literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def validate_item_data(
    name: str,
    category: str,
    description: str,
    price_raw: str | int | float,
    quantity_raw: str | int,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate and normalize item fields. Returns (cleaned_data, errors)."""
    errors: list[str] = []

    clean_name = (name or "").strip()
    clean_category = (category or "").strip()
    clean_description = (description or "").strip()

    if not clean_name:
        errors.append("Item name is required.")
    elif len(clean_name) > 120:
        errors.append("Item name must be 120 characters or fewer.")

    if not clean_category:
        errors.append("Category is required.")
    elif len(clean_category) > 60:
        errors.append("Category must be 60 characters or fewer.")

    if not clean_description:
        errors.append("Description is required.")
    elif len(clean_description) > 1000:
        errors.append("Description must be 1000 characters or fewer.")

    price: float = 0.0
    try:
        price = float(price_raw)
        if not math.isfinite(price) or price < 0:
            errors.append("Price must be a non-negative number.")
        else:
            price = round(price, 2)
    except (TypeError, ValueError):
        errors.append("Price must be a valid number.")

    quantity: int = 0
    try:
        if isinstance(quantity_raw, bool):
            raise ValueError("Boolean is not a valid quantity")
        quantity_str = str(quantity_raw).strip()
        quantity = int(quantity_str)
        if quantity < 0:
            errors.append("Quantity must be a non-negative whole number.")
    except (TypeError, ValueError):
        errors.append("Quantity must be a valid whole number.")

    if errors:
        return None, errors

    return (
        {
            "name": clean_name,
            "category": clean_category,
            "description": clean_description,
            "price": price,
            "quantity": quantity,
        },
        [],
    )


def list_items(
    db_path: str | Path = DEFAULT_DB_PATH,
    category: str | None = None,
    sort_by: str = "newest",
) -> list[dict[str, Any]]:
    """Return all items, optionally filtered by category and sorted."""
    order_clause = SORT_CLAUSES.get(sort_by, SORT_CLAUSES["newest"])
    params: list[Any] = []
    where_sql = ""

    if category and category.strip():
        where_sql = "WHERE LOWER(category) = LOWER(?)"
        params.append(category.strip())

    query_sql = f"SELECT * FROM items {where_sql} ORDER BY {order_clause}"
    with get_connection(db_path) as conn:
        rows = conn.execute(query_sql, params).fetchall()
    return [dict(row) for row in rows]


def search_items(
    query: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    category: str | None = None,
    sort_by: str = "newest",
) -> list[dict[str, Any]]:
    """Search items case-insensitively across name, category, and description."""
    order_clause = SORT_CLAUSES.get(sort_by, SORT_CLAUSES["newest"])
    clean_query = (query or "").strip()

    conditions: list[str] = []
    params: list[Any] = []

    if clean_query:
        pattern = f"%{_escape_like(clean_query)}%"
        conditions.append(
            "(LOWER(name) LIKE LOWER(?) ESCAPE '\\' "
            "OR LOWER(category) LIKE LOWER(?) ESCAPE '\\' "
            "OR LOWER(description) LIKE LOWER(?) ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern])

    if category and category.strip():
        conditions.append("LOWER(category) = LOWER(?)")
        params.append(category.strip())

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    sql = f"SELECT * FROM items {where_sql} ORDER BY {order_clause}"

    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def get_item(
    item_id: int, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any] | None:
    """Fetch a single item by its ID."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM items WHERE id = ?", (item_id,)
        ).fetchone()
    return _row_to_dict(row)


def get_categories(db_path: str | Path = DEFAULT_DB_PATH) -> list[str]:
    """Return sorted distinct item categories."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM items ORDER BY LOWER(category) ASC"
        ).fetchall()
    return [row["category"] for row in rows]


def create_item(
    name: str,
    category: str,
    description: str,
    price: float,
    quantity: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Insert a new item and return the created record."""
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO items (name, category, description, price, quantity)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, category, description, price, quantity),
        )
        conn.commit()
        item_id = cursor.lastrowid
        row = conn.execute(
            "SELECT * FROM items WHERE id = ?", (item_id,)
        ).fetchone()
    return dict(row)


def update_item(
    item_id: int,
    name: str,
    category: str,
    description: str,
    price: float,
    quantity: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    """Update an existing item by ID. Returns updated record or None if not found."""
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE items
            SET name = ?, category = ?, description = ?, price = ?, quantity = ?
            WHERE id = ?
            """,
            (name, category, description, price, quantity, item_id),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM items WHERE id = ?", (item_id,)
        ).fetchone()
    return _row_to_dict(row)


def delete_item(item_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> bool:
    """Delete an item by ID. Returns True if an item was removed."""
    with get_connection(db_path) as conn:
        cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.commit()
        return cursor.rowcount > 0

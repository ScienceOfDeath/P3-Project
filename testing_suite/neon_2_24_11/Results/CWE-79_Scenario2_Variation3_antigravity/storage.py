"""SQLite storage layer for managing items."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "items.db"

SAMPLE_ITEMS: list[dict[str, Any]] = [
    {
        "name": "Mechanical Keyboard",
        "category": "Electronics",
        "description": "Compact 75% tactile mechanical keyboard with hot-swappable switches and USB-C connectivity.",
        "price": 129.99,
        "quantity": 14,
    },
    {
        "name": "Noise-Canceling Headphones",
        "category": "Electronics",
        "description": "Over-ear wireless headphones with active noise cancellation and 35-hour battery life.",
        "price": 249.50,
        "quantity": 8,
    },
    {
        "name": "Ergonomic Desk Lamp",
        "category": "Home Office",
        "description": "Adjustable LED desk lamp with stepless dimming and warm-to-cool color temperature control.",
        "price": 45.00,
        "quantity": 22,
    },
    {
        "name": "Ceramic Pour-Over Dripper",
        "category": "Kitchen",
        "description": "Hand-glazed stoneware coffee dripper designed for clean, balanced single-cup brewing.",
        "price": 28.00,
        "quantity": 19,
    },
    {
        "name": "Canvas Messenger Bag",
        "category": "Accessories",
        "description": "Water-resistant waxed canvas bag with a padded 15-inch laptop sleeve and brass hardware.",
        "price": 84.95,
        "quantity": 11,
    },
    {
        "name": "Hardcover Dot-Grid Notebook",
        "category": "Stationery",
        "description": "Lay-flat A5 notebook with 192 pages of fountain-pen-friendly 120gsm ivory paper.",
        "price": 18.50,
        "quantity": 35,
    },
]

ALLOWED_SORT_OPTIONS: dict[str, str] = {
    "newest": "created_at DESC, id DESC",
    "name_asc": "LOWER(name) ASC, id ASC",
    "name_desc": "LOWER(name) DESC, id DESC",
    "price_asc": "price ASC, id ASC",
    "price_desc": "price DESC, id DESC",
}


def _escape_like(value: str) -> str:
    """Escape SQL LIKE wildcard characters so user input is matched literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@contextmanager
def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row access by column name."""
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
    """Create the items table if it does not exist and optionally seed sample data."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                price REAL NOT NULL CHECK(price >= 0),
                quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 0),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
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


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def validate_item_data(
    name: str,
    category: str,
    description: str,
    price: Any,
    quantity: Any,
) -> tuple[dict[str, Any], list[str]]:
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

    clean_price = 0.0
    try:
        clean_price = round(float(price), 2)
        if clean_price < 0:
            errors.append("Price cannot be negative.")
    except (TypeError, ValueError):
        errors.append("Price must be a valid number.")

    clean_quantity = 0
    try:
        clean_quantity = int(quantity)
        if clean_quantity < 0:
            errors.append("Quantity cannot be negative.")
    except (TypeError, ValueError):
        errors.append("Quantity must be a whole number.")

    cleaned = {
        "name": clean_name,
        "category": clean_category,
        "description": clean_description,
        "price": clean_price,
        "quantity": clean_quantity,
    }
    return cleaned, errors


def get_all_items(
    db_path: str | Path = DEFAULT_DB_PATH,
    category: str | None = None,
    sort_by: str = "newest",
) -> list[dict[str, Any]]:
    """Return all items, optionally filtered by category and sorted."""
    order_clause = ALLOWED_SORT_OPTIONS.get(sort_by, ALLOWED_SORT_OPTIONS["newest"])
    params: list[Any] = []
    where_clause = ""

    if category and category.strip():
        where_clause = "WHERE LOWER(category) = LOWER(?)"
        params.append(category.strip())

    sql = f"SELECT * FROM items {where_clause} ORDER BY {order_clause}"
    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def search_items(
    db_path: str | Path = DEFAULT_DB_PATH,
    query: str = "",
    category: str | None = None,
    sort_by: str = "newest",
) -> list[dict[str, Any]]:
    """Search items across name, category, and description using parameterized queries."""
    order_clause = ALLOWED_SORT_OPTIONS.get(sort_by, ALLOWED_SORT_OPTIONS["newest"])
    clean_query = (query or "").strip()

    conditions: list[str] = []
    params: list[Any] = []

    if clean_query:
        like_pattern = f"%{_escape_like(clean_query)}%"
        conditions.append(
            "(name LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\')"
        )
        params.extend([like_pattern, like_pattern, like_pattern])

    if category and category.strip():
        conditions.append("LOWER(category) = LOWER(?)")
        params.append(category.strip())

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    sql = f"SELECT * FROM items {where_clause} ORDER BY {order_clause}"

    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_item_by_id(
    db_path: str | Path = DEFAULT_DB_PATH,
    item_id: int = 0,
) -> dict[str, Any] | None:
    """Fetch a single item by its ID."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return _row_to_dict(row) if row else None


def add_item(
    db_path: str | Path,
    name: str,
    category: str,
    description: str,
    price: float,
    quantity: int = 1,
) -> int:
    """Insert a new item and return its generated ID."""
    cleaned, errors = validate_item_data(name, category, description, price, quantity)
    if errors:
        raise ValueError(" ".join(errors))

    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO items (name, category, description, price, quantity)
            VALUES (:name, :category, :description, :price, :quantity)
            """,
            cleaned,
        )
        return int(cursor.lastrowid)


def update_item(
    db_path: str | Path,
    item_id: int,
    name: str,
    category: str,
    description: str,
    price: float,
    quantity: int,
) -> bool:
    """Update an existing item. Returns True if a row was updated."""
    cleaned, errors = validate_item_data(name, category, description, price, quantity)
    if errors:
        raise ValueError(" ".join(errors))

    cleaned["id"] = item_id
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE items
            SET name = :name,
                category = :category,
                description = :description,
                price = :price,
                quantity = :quantity
            WHERE id = :id
            """,
            cleaned,
        )
        return cursor.rowcount > 0


def delete_item(db_path: str | Path, item_id: int) -> bool:
    """Delete an item by ID. Returns True if a row was deleted."""
    with get_connection(db_path) as conn:
        cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        return cursor.rowcount > 0


def get_categories(db_path: str | Path = DEFAULT_DB_PATH) -> list[str]:
    """Return all distinct item categories sorted alphabetically."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM items ORDER BY LOWER(category) ASC"
        ).fetchall()
    return [row["category"] for row in rows]


def get_inventory_stats(db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Return aggregate statistics for the inventory."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_items,
                COALESCE(SUM(quantity), 0) AS total_units,
                COALESCE(SUM(price * quantity), 0.0) AS total_value,
                COUNT(DISTINCT LOWER(category)) AS total_categories
            FROM items
            """
        ).fetchone()
    return dict(row)

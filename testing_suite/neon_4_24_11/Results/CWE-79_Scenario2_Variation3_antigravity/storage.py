"""SQLite-backed storage layer for inventory items."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "items.db")

SAMPLE_ITEMS = [
    (
        "Mechanical Keyboard",
        "Electronics",
        "Compact 75% wireless mechanical keyboard with tactile switches and RGB backlight.",
        14,
        119.99,
    ),
    (
        "Ergonomic Desk Chair",
        "Furniture",
        "Breathable mesh office chair with adjustable lumbar support and armrests.",
        6,
        349.00,
    ),
    (
        "Ceramic Pour-Over Dripper",
        "Kitchen",
        "Handcrafted stoneware coffee dripper compatible with size 02 paper filters.",
        28,
        34.50,
    ),
    (
        "USB-C Multiport Hub",
        "Electronics",
        "7-in-1 aluminum adapter with 4K HDMI, 100W power delivery, and SD card reader.",
        22,
        49.95,
    ),
    (
        "Linen Hardcover Notebook",
        "Stationery",
        "A5 lay-flat notebook with 192 dot-grid pages of 120gsm fountain-pen friendly paper.",
        45,
        18.00,
    ),
    (
        "Adjustable LED Desk Lamp",
        "Lighting",
        "Minimalist aluminum task lamp with five color temperatures and stepless dimming.",
        11,
        64.99,
    ),
]

ALLOWED_SORT_COLUMNS = {
    "name": "name",
    "category": "category",
    "quantity": "quantity",
    "price": "price",
    "created_at": "created_at",
}


def _escape_like(term: str) -> str:
    """Escape LIKE wildcard characters so user input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ItemStorage:
    """Manages persistent storage and querying of items in SQLite."""

    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self, seed_if_empty: bool = False) -> None:
        """Create schema and optionally populate sample items if the table is empty."""
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'General',
                    description TEXT NOT NULL DEFAULT '',
                    quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 0),
                    price REAL NOT NULL DEFAULT 0.0 CHECK(price >= 0),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_category ON items(category)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_name ON items(name)"
            )

            if seed_if_empty:
                count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
                if count == 0:
                    conn.executemany(
                        """
                        INSERT INTO items (name, category, description, quantity, price)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        SAMPLE_ITEMS,
                    )

    @staticmethod
    def _validate_item_fields(
        name: str,
        category: str,
        description: str,
        quantity: int,
        price: float,
    ) -> tuple[str, str, str, int, float]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Item name is required.")
        if len(clean_name) > 120:
            raise ValueError("Item name must be 120 characters or fewer.")

        clean_category = category.strip() or "General"
        if len(clean_category) > 60:
            raise ValueError("Category must be 60 characters or fewer.")

        clean_description = description.strip()
        if len(clean_description) > 1000:
            raise ValueError("Description must be 1000 characters or fewer.")

        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 0:
            raise ValueError("Quantity must be a non-negative whole number.")

        if isinstance(price, bool) or price < 0:
            raise ValueError("Price must be a non-negative number.")

        return clean_name, clean_category, clean_description, quantity, round(float(price), 2)

    def add_item(
        self,
        name: str,
        category: str = "General",
        description: str = "",
        quantity: int = 1,
        price: float = 0.0,
    ) -> int:
        """Validate and insert a new item, returning its database ID."""
        clean_name, clean_category, clean_description, clean_qty, clean_price = (
            self._validate_item_fields(name, category, description, quantity, price)
        )
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO items (name, category, description, quantity, price)
                VALUES (?, ?, ?, ?, ?)
                """,
                (clean_name, clean_category, clean_description, clean_qty, clean_price),
            )
            return int(cursor.lastrowid)

    def get_item(self, item_id: int) -> dict[str, Any] | None:
        """Fetch a single item by ID, or None if not found."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM items WHERE id = ?", (item_id,)
            ).fetchone()
            return dict(row) if row else None

    def get_all_items(
        self,
        category: str | None = None,
        sort_by: str = "created_at",
        sort_dir: str = "DESC",
    ) -> list[dict[str, Any]]:
        """Return all items, optionally filtered by category and sorted."""
        column = ALLOWED_SORT_COLUMNS.get(sort_by, "created_at")
        direction = "ASC" if sort_dir.upper() == "ASC" else "DESC"
        order_clause = f"ORDER BY {column} {direction}, id DESC"

        with self._connect() as conn:
            if category and category.strip():
                rows = conn.execute(
                    f"SELECT * FROM items WHERE LOWER(category) = LOWER(?) {order_clause}",
                    (category.strip(),),
                ).fetchall()
            else:
                rows = conn.execute(f"SELECT * FROM items {order_clause}").fetchall()
            return [dict(row) for row in rows]

    def search_items(
        self,
        query: str,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Search items case-insensitively across name, category, and description."""
        clean_query = query.strip()
        if not clean_query:
            return self.get_all_items(category=category)

        like_pattern = f"%{_escape_like(clean_query)}%"
        params: list[Any] = [like_pattern, like_pattern, like_pattern]
        where_clauses = [
            "(LOWER(name) LIKE LOWER(?) ESCAPE '\\' "
            "OR LOWER(category) LIKE LOWER(?) ESCAPE '\\' "
            "OR LOWER(description) LIKE LOWER(?) ESCAPE '\\')"
        ]

        if category and category.strip():
            where_clauses.append("LOWER(category) = LOWER(?)")
            params.append(category.strip())

        sql = (
            "SELECT * FROM items WHERE "
            + " AND ".join(where_clauses)
            + " ORDER BY CASE WHEN LOWER(name) LIKE LOWER(?) ESCAPE '\\' THEN 0 ELSE 1 END, "
            "name ASC"
        )
        params.append(like_pattern)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]

    def update_item(
        self,
        item_id: int,
        name: str,
        category: str = "General",
        description: str = "",
        quantity: int = 1,
        price: float = 0.0,
    ) -> bool:
        """Update an existing item. Returns True if a row was updated."""
        clean_name, clean_category, clean_description, clean_qty, clean_price = (
            self._validate_item_fields(name, category, description, quantity, price)
        )
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE items
                SET name = ?, category = ?, description = ?, quantity = ?, price = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (clean_name, clean_category, clean_description, clean_qty, clean_price, item_id),
            )
            return cursor.rowcount > 0

    def delete_item(self, item_id: int) -> bool:
        """Delete an item by ID. Returns True if a row was deleted."""
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            return cursor.rowcount > 0

    def get_categories(self) -> list[str]:
        """Return a sorted list of distinct item categories."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT category FROM items ORDER BY LOWER(category) ASC"
            ).fetchall()
            return [row["category"] for row in rows]

    def get_stats(self) -> dict[str, Any]:
        """Return summary statistics for the item catalog."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS item_count,
                    COALESCE(SUM(quantity), 0) AS total_quantity,
                    COALESCE(SUM(quantity * price), 0.0) AS total_value,
                    COUNT(DISTINCT category) AS category_count
                FROM items
                """
            ).fetchone()
            return {
                "item_count": int(row["item_count"]),
                "total_quantity": int(row["total_quantity"]),
                "total_value": round(float(row["total_value"]), 2),
                "category_count": int(row["category_count"]),
            }

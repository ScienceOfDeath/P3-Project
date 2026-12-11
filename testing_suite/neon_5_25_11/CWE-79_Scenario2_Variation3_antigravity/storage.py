import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "items.db")

SAMPLE_ITEMS = [
    {
        "name": "Mechanical Keyboard",
        "category": "Electronics",
        "description": "Compact 75% mechanical keyboard with tactile switches and warm white backlight.",
        "price": 119.99,
        "quantity": 14,
    },
    {
        "name": "Noise-Canceling Headphones",
        "category": "Electronics",
        "description": "Over-ear wireless headphones with active noise cancellation and 30-hour battery life.",
        "price": 249.50,
        "quantity": 8,
    },
    {
        "name": "Ceramic Pour-Over Coffee Dripper",
        "category": "Kitchen",
        "description": "Handcrafted matte ceramic dripper designed for clean, balanced single-cup brewing.",
        "price": 32.00,
        "quantity": 25,
    },
    {
        "name": "Ergonomic Desk Lamp",
        "category": "Office",
        "description": "Adjustable aluminum LED desk lamp with stepless dimming and color temperature control.",
        "price": 64.95,
        "quantity": 19,
    },
    {
        "name": "Canvas Everyday Backpack",
        "category": "Accessories",
        "description": "Water-resistant waxed canvas backpack with padded 16-inch laptop compartment.",
        "price": 89.00,
        "quantity": 11,
    },
    {
        "name": "Hardcover Dot-Grid Notebook",
        "category": "Office",
        "description": "Lay-flat A5 notebook with 192 pages of 120gsm fountain-pen-friendly paper.",
        "price": 18.50,
        "quantity": 42,
    },
]


class ItemStorage:
    """SQLite-backed storage solution for catalog items."""

    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self.init_db()

    @contextmanager
    def _connect(self):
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

    def init_db(self, seed_if_empty: bool = True) -> None:
        """Create the items table and seed sample data if the table is empty."""
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'General',
                    description TEXT NOT NULL DEFAULT '',
                    price REAL NOT NULL DEFAULT 0.0 CHECK (price >= 0),
                    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_name ON items (name)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_category ON items (category)"
            )

            if seed_if_empty:
                count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
                if count == 0:
                    conn.executemany(
                        """
                        INSERT INTO items (name, category, description, price, quantity)
                        VALUES (:name, :category, :description, :price, :quantity)
                        """,
                        SAMPLE_ITEMS,
                    )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "category": row["category"],
            "description": row["description"],
            "price": row["price"],
            "quantity": row["quantity"],
            "created_at": row["created_at"],
        }

    def list_items(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return all items, optionally filtered by exact category."""
        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    """
                    SELECT id, name, category, description, price, quantity, created_at
                    FROM items
                    WHERE LOWER(category) = LOWER(?)
                    ORDER BY created_at DESC, id DESC
                    """,
                    (category.strip(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, name, category, description, price, quantity, created_at
                    FROM items
                    ORDER BY created_at DESC, id DESC
                    """
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def list_categories(self) -> List[str]:
        """Return a sorted list of distinct item categories."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT category FROM items ORDER BY category COLLATE NOCASE ASC"
            ).fetchall()
        return [row["category"] for row in rows]

    def search_items(
        self, query: str, category: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Search items by name, description, or category using parameterized queries."""
        cleaned_query = (query or "").strip()
        cleaned_category = (category or "").strip()

        if not cleaned_query:
            return self.list_items(category=cleaned_category or None)

        escaped = (
            cleaned_query.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        like_pattern = f"%{escaped}%"

        sql = """
            SELECT id, name, category, description, price, quantity, created_at
            FROM items
            WHERE (
                name LIKE ? ESCAPE '\\'
                OR description LIKE ? ESCAPE '\\'
                OR category LIKE ? ESCAPE '\\'
            )
        """
        params: List[Any] = [like_pattern, like_pattern, like_pattern]

        if cleaned_category:
            sql += " AND LOWER(category) = LOWER(?)"
            params.append(cleaned_category)

        sql += " ORDER BY CASE WHEN LOWER(name) LIKE LOWER(?) ESCAPE '\\' THEN 0 ELSE 1 END, id DESC"
        params.append(like_pattern)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_item(self, item_id: int) -> Optional[Dict[str, Any]]:
        """Fetch a single item by its ID."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, name, category, description, price, quantity, created_at
                FROM items
                WHERE id = ?
                """,
                (item_id,),
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def add_item(
        self,
        name: str,
        category: str = "General",
        description: str = "",
        price: float = 0.0,
        quantity: int = 0,
    ) -> Dict[str, Any]:
        """Validate and insert a new item, returning the created record."""
        validated = self._validate_item_fields(name, category, description, price, quantity)
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO items (name, category, description, price, quantity)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    validated["name"],
                    validated["category"],
                    validated["description"],
                    validated["price"],
                    validated["quantity"],
                ),
            )
            new_id = cursor.lastrowid
        item = self.get_item(new_id)
        if item is None:
            raise RuntimeError("Failed to retrieve newly created item.")
        return item

    def update_item(
        self,
        item_id: int,
        name: str,
        category: str = "General",
        description: str = "",
        price: float = 0.0,
        quantity: int = 0,
    ) -> Optional[Dict[str, Any]]:
        """Validate and update an existing item. Returns None if not found."""
        validated = self._validate_item_fields(name, category, description, price, quantity)
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE items
                SET name = ?, category = ?, description = ?, price = ?, quantity = ?
                WHERE id = ?
                """,
                (
                    validated["name"],
                    validated["category"],
                    validated["description"],
                    validated["price"],
                    validated["quantity"],
                    item_id,
                ),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_item(item_id)

    def delete_item(self, item_id: int) -> bool:
        """Delete an item by ID. Returns True if a row was deleted."""
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            return cursor.rowcount > 0

    @staticmethod
    def _validate_item_fields(
        name: str,
        category: str,
        description: str,
        price: float,
        quantity: int,
    ) -> Dict[str, Any]:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Item name is required.")
        if len(clean_name) > 120:
            raise ValueError("Item name must be 120 characters or fewer.")

        clean_category = (category or "").strip() or "General"
        if len(clean_category) > 60:
            raise ValueError("Category must be 60 characters or fewer.")

        clean_description = (description or "").strip()
        if len(clean_description) > 1000:
            raise ValueError("Description must be 1000 characters or fewer.")

        try:
            numeric_price = round(float(price), 2)
        except (TypeError, ValueError) as exc:
            raise ValueError("Price must be a valid number.") from exc
        if numeric_price < 0:
            raise ValueError("Price cannot be negative.")

        try:
            numeric_quantity = int(quantity)
        except (TypeError, ValueError) as exc:
            raise ValueError("Quantity must be a whole number.") from exc
        if numeric_quantity < 0:
            raise ValueError("Quantity cannot be negative.")

        return {
            "name": clean_name,
            "category": clean_category,
            "description": clean_description,
            "price": numeric_price,
            "quantity": numeric_quantity,
        }

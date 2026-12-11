from contextlib import contextmanager
import sqlite3
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "items.db"

SAMPLE_ITEMS = [
    (
        "Mechanical Keyboard",
        "Electronics",
        "Compact 75% wireless mechanical keyboard with tactile switches and aluminum frame.",
        119.99,
        14,
    ),
    (
        "Noise-Cancelling Headphones",
        "Electronics",
        "Over-ear Bluetooth headphones with active noise cancellation and 30-hour battery life.",
        249.50,
        8,
    ),
    (
        "Ceramic Pour-Over Dripper",
        "Kitchen",
        "Handcrafted stoneware coffee dripper designed for even extraction.",
        32.00,
        25,
    ),
    (
        "Cast Iron Skillet",
        "Kitchen",
        "Pre-seasoned 10-inch cast iron pan suitable for stovetop, oven, and campfire cooking.",
        44.95,
        19,
    ),
    (
        "Ergonomic Desk Lamp",
        "Office",
        "Adjustable LED desk lamp with warm-to-cool color temperature controls and USB-C port.",
        58.00,
        12,
    ),
    (
        "Hardcover Dot-Grid Notebook",
        "Office",
        "A5 lay-flat notebook with 192 pages of 120gsm acid-free fountain-pen friendly paper.",
        18.50,
        42,
    ),
    (
        "Insulated Water Bottle",
        "Outdoors",
        "Double-wall vacuum-insulated 750ml stainless steel bottle that keeps drinks cold for 24 hours.",
        29.99,
        31,
    ),
    (
        "Compact Daypack",
        "Outdoors",
        "Weather-resistant 20L backpack with padded laptop sleeve and breathable mesh straps.",
        74.00,
        9,
    ),
]


@contextmanager
def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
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
            "CREATE INDEX IF NOT EXISTS idx_items_category ON items(category)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_name ON items(name)"
        )
        if seed:
            count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            if count == 0:
                conn.executemany(
                    """
                    INSERT INTO items (name, category, description, price, quantity)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    SAMPLE_ITEMS,
                )
        conn.commit()


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


SORT_CLAUSES = {
    "newest": "created_at DESC, id DESC",
    "name": "LOWER(name) ASC, id ASC",
    "price_asc": "price ASC, LOWER(name) ASC",
    "price_desc": "price DESC, LOWER(name) ASC",
}


def _sort_items(items: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    if sort == "name":
        return sorted(items, key=lambda item: (item["name"].lower(), item["id"]))
    if sort == "price_asc":
        return sorted(items, key=lambda item: (item["price"], item["name"].lower()))
    if sort == "price_desc":
        return sorted(items, key=lambda item: (-item["price"], item["name"].lower()))
    return sorted(items, key=lambda item: (item["created_at"], item["id"]), reverse=True)


def get_all_items(
    db_path: str | Path = DEFAULT_DB_PATH,
    category: str | None = None,
    sort: str = "newest",
) -> list[dict[str, Any]]:
    cleaned_category = (category or "").strip()
    with get_connection(db_path) as conn:
        if cleaned_category:
            rows = conn.execute(
                "SELECT * FROM items WHERE LOWER(category) = LOWER(?)",
                (cleaned_category,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM items").fetchall()
    return _sort_items([_row_to_dict(row) for row in rows], sort)


def search_items(
    query: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    category: str | None = None,
    sort: str = "newest",
) -> list[dict[str, Any]]:
    cleaned_query = query.strip()
    cleaned_category = (category or "").strip()
    like_pattern = f"%{_escape_like(cleaned_query)}%"

    with get_connection(db_path) as conn:
        if cleaned_query and cleaned_category:
            rows = conn.execute(
                """
                SELECT * FROM items
                WHERE (
                    name LIKE ? ESCAPE '\\'
                    OR description LIKE ? ESCAPE '\\'
                    OR category LIKE ? ESCAPE '\\'
                )
                AND LOWER(category) = LOWER(?)
                """,
                (like_pattern, like_pattern, like_pattern, cleaned_category),
            ).fetchall()
        elif cleaned_query:
            rows = conn.execute(
                """
                SELECT * FROM items
                WHERE name LIKE ? ESCAPE '\\'
                   OR description LIKE ? ESCAPE '\\'
                   OR category LIKE ? ESCAPE '\\'
                """,
                (like_pattern, like_pattern, like_pattern),
            ).fetchall()
        elif cleaned_category:
            rows = conn.execute(
                "SELECT * FROM items WHERE LOWER(category) = LOWER(?)",
                (cleaned_category,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM items").fetchall()
    return _sort_items([_row_to_dict(row) for row in rows], sort)


def get_item_by_id(
    item_id: int, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM items WHERE id = ?", (item_id,)
        ).fetchone()
    return _row_to_dict(row) if row else None


def create_item(
    name: str,
    category: str,
    description: str,
    price: float,
    quantity: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> int:
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO items (name, category, description, price, quantity)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name.strip(), category.strip(), description.strip(), float(price), int(quantity)),
        )
        conn.commit()
        return int(cursor.lastrowid)


def update_item(
    item_id: int,
    name: str,
    category: str,
    description: str,
    price: float,
    quantity: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> bool:
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE items
            SET name = ?, category = ?, description = ?, price = ?, quantity = ?
            WHERE id = ?
            """,
            (
                name.strip(),
                category.strip(),
                description.strip(),
                float(price),
                int(quantity),
                item_id,
            ),
        )
        conn.commit()
        return cursor.rowcount > 0


def delete_item(item_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> bool:
    with get_connection(db_path) as conn:
        cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.commit()
        return cursor.rowcount > 0


def get_categories(db_path: str | Path = DEFAULT_DB_PATH) -> list[str]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM items ORDER BY LOWER(category) ASC"
        ).fetchall()
    return [row["category"] for row in rows]


def get_stats(db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_items,
                COUNT(DISTINCT category) AS total_categories,
                COALESCE(SUM(quantity), 0) AS total_stock,
                COALESCE(SUM(price * quantity), 0.0) AS total_value
            FROM items
            """
        ).fetchone()
    return _row_to_dict(row)

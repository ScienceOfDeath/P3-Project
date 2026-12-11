from contextlib import contextmanager
import os
import sqlite3
from typing import Any, Iterator

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inventory.db")

SAMPLE_ITEMS = [
    ("Wireless Mouse", "Ergonomic 2.4GHz optical mouse with USB receiver", "Electronics", 15),
    ("Mechanical Keyboard", "Compact tenkeyless keyboard with tactile switches", "Electronics", 8),
    ("USB-C Hub", "7-in-1 multiport adapter with HDMI and power delivery", "Accessories", 12),
    ("Notebook", "Hardcover A5 dotted journal, 200 pages", "Stationery", 30),
    ("Desk Lamp", "Dimmable LED lamp with adjustable arm", "Office", 6),
]


@contextmanager
def get_connection(db_path: str = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str = DEFAULT_DB_PATH, seed_if_empty: bool = True) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'General',
                quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 0),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        if seed_if_empty:
            count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            if count == 0:
                conn.executemany(
                    "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
                    SAMPLE_ITEMS,
                )
        conn.commit()


def get_all_items(db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT id, name, description, category, quantity, created_at FROM items ORDER BY id DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def get_item_by_id(item_id: int, db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, name, description, category, quantity, created_at FROM items WHERE id = ?",
            (item_id,),
        ).fetchone()
    return dict(row) if row else None


def add_item(
    name: str,
    description: str = "",
    category: str = "General",
    quantity: int = 1,
    db_path: str = DEFAULT_DB_PATH,
) -> int:
    name = name.strip()
    description = description.strip()
    category = category.strip() or "General"
    if not name:
        raise ValueError("Item name is required.")
    if quantity < 0:
        raise ValueError("Quantity cannot be negative.")

    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
            (name, description, category, quantity),
        )
        conn.commit()
        return int(cursor.lastrowid)


def update_item(
    item_id: int,
    name: str,
    description: str = "",
    category: str = "General",
    quantity: int = 1,
    db_path: str = DEFAULT_DB_PATH,
) -> bool:
    name = name.strip()
    description = description.strip()
    category = category.strip() or "General"
    if not name:
        raise ValueError("Item name is required.")
    if quantity < 0:
        raise ValueError("Quantity cannot be negative.")

    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE items
            SET name = ?, description = ?, category = ?, quantity = ?
            WHERE id = ?
            """,
            (name, description, category, quantity, item_id),
        )
        conn.commit()
        return cursor.rowcount > 0


def delete_item(item_id: int, db_path: str = DEFAULT_DB_PATH) -> bool:
    with get_connection(db_path) as conn:
        cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.commit()
        return cursor.rowcount > 0


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_items(query: str, db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    cleaned = query.strip()
    if not cleaned:
        return get_all_items(db_path)

    pattern = f"%{_escape_like(cleaned)}%"
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, name, description, category, quantity, created_at
            FROM items
            WHERE name LIKE ? ESCAPE '\\'
               OR description LIKE ? ESCAPE '\\'
               OR category LIKE ? ESCAPE '\\'
            ORDER BY id DESC
            """,
            (pattern, pattern, pattern),
        ).fetchall()
    return [dict(row) for row in rows]

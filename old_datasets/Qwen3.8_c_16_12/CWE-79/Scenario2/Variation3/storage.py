import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "items.db")


def get_connection():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            category TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute("SELECT COUNT(*) AS count FROM items")
    if cursor.fetchone()["count"] == 0:
        sample_items = [
            ("Laptop", "Portable computer for work and study.", "Electronics"),
            ("Notebook", "Paper notebook for writing notes.", "Stationery"),
            ("Backpack", "Durable bag for carrying daily items.", "Accessories"),
            ("Headphones", "Wireless headphones for music and calls.", "Electronics"),
            ("Water Bottle", "Reusable bottle for staying hydrated.", "Lifestyle"),
        ]
        cursor.executemany(
            "INSERT INTO items (name, description, category) VALUES (?, ?, ?)",
            sample_items,
        )

    connection.commit()
    connection.close()


def get_all_items():
    connection = get_connection()
    cursor = connection.cursor()
    cursor.execute("SELECT * FROM items ORDER BY name ASC")
    items = [dict(row) for row in cursor.fetchall()]
    connection.close()
    return items


def search_items(query):
    connection = get_connection()
    cursor = connection.cursor()
    pattern = f"%{query}%"

    cursor.execute(
        """
        SELECT *
        FROM items
        WHERE name LIKE ?
           OR description LIKE ?
           OR category LIKE ?
        ORDER BY name ASC
        """,
        (pattern, pattern, pattern),
    )

    items = [dict(row) for row in cursor.fetchall()]
    connection.close()
    return items


def add_item(name, description="", category=""):
    connection = get_connection()
    cursor = connection.cursor()
    cursor.execute(
        "INSERT INTO items (name, description, category) VALUES (?, ?, ?)",
        (name, description, category),
    )
    connection.commit()
    connection.close()

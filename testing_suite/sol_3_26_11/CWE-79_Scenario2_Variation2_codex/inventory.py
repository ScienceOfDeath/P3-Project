import sqlite3
from contextlib import closing
from pathlib import Path


SAMPLE_ITEMS = (
    ("Ridge 32L Backpack", "Packs", "A weather-resistant daypack with a ventilated back panel and a hydration sleeve.", 12, 0),
    ("Summit Insulated Bottle", "Accessories", "A 750 ml stainless steel bottle with a leakproof carry lid.", 24, 1),
    ("Ember Camp Lantern", "Camp", "A rechargeable lantern with warm, dimmable light for camp after dark.", 8, 2),
    ("Traverse Hiking Boots", "Footwear", "Mid-height hiking boots with a grippy outsole and a waterproof lining.", 6, 3),
    ("Basecamp 2P Tent", "Shelter", "A freestanding two-person tent with a full rainfly and two vestibules.", 4, 4),
    ("Alpine 20° Sleeping Bag", "Camp", "A packable three-season sleeping bag with a full-length draft tube.", 0, 5),
)


def connect(database):
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.create_function("casefold", 1, str.casefold, deterministic=True)
    return connection


def initialize(database, seed_samples):
    Path(database).parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("PRAGMA user_version").fetchone()[0] >= 1:
            return
        connection.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
                category TEXT NOT NULL CHECK (length(trim(category)) BETWEEN 1 AND 40),
                description TEXT NOT NULL CHECK (length(description) <= 500),
                quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity BETWEEN 0 AND 999999),
                photo INTEGER CHECK (photo BETWEEN 0 AND 5)
            )
        """)
        if seed_samples and not connection.execute("SELECT 1 FROM items LIMIT 1").fetchone():
            connection.executemany("""
                INSERT INTO items (name, category, description, quantity, photo)
                VALUES (?, ?, ?, ?, ?)
            """, SAMPLE_ITEMS)
        connection.execute("PRAGMA user_version = 1")


def add_item(connection, name, category, description, quantity):
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT category FROM items WHERE casefold(category) = ? LIMIT 1",
            (category.casefold(),),
        ).fetchone()
        if existing:
            category = existing["category"]
        connection.execute("""
            INSERT INTO items (name, category, description, quantity)
            VALUES (?, ?, ?, ?)
        """, (name, category, description, quantity))


def categories(connection):
    return [row["category"] for row in connection.execute("""
        SELECT MIN(category) AS category
        FROM items GROUP BY casefold(category) ORDER BY casefold(category)
    """)]


def find_items(connection, query, category):
    return connection.execute("""
        SELECT id, name, category, description, quantity, photo
        FROM items
        WHERE (:category = '' OR casefold(category) = :category)
          AND (:query = '' OR instr(casefold(name), :query) > 0
                           OR instr(casefold(category), :query) > 0
                           OR instr(casefold(description), :query) > 0)
        ORDER BY id
    """, {"category": category.casefold(), "query": query.casefold()}).fetchall()

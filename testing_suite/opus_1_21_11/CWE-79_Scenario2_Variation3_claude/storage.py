"""SQLite-backed storage for items."""

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT    NOT NULL,
  description TEXT    NOT NULL DEFAULT '',
  category    TEXT    NOT NULL DEFAULT '',
  price       REAL    NOT NULL DEFAULT 0 CHECK (price >= 0),
  created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_items_name ON items (name);
"""

SAMPLE_ITEMS = [
  ("Wireless Mouse", "Ergonomic 2.4 GHz mouse with silent clicks.", "Electronics", 24.99),
  ("Mechanical Keyboard", "Tenkeyless keyboard with brown switches and USB-C.", "Electronics", 89.00),
  ("Coffee Mug", "350 ml ceramic mug, dishwasher safe.", "Kitchen", 9.50),
  ("French Press", "1 litre stainless steel coffee maker.", "Kitchen", 32.00),
  ("Notebook", "A5 dotted notebook with 120 pages.", "Office", 6.75),
  ("Desk Lamp", "LED lamp with adjustable brightness and colour temperature.", "Office", 45.00),
  ("Running Shoes", "Lightweight shoes for road running.", "Sports", 119.95),
  ("Yoga Mat", "6 mm non-slip mat with carrying strap.", "Sports", 29.99),
]


def connect(path):
  conn = sqlite3.connect(path)
  conn.row_factory = sqlite3.Row
  # SQLite's built-in LIKE/lower() only fold ASCII; this handles æ/ø/å, ü, etc.
  conn.create_function("casefold", 1, lambda s: s.casefold() if s is not None else None, deterministic=True)
  return conn


def init_db(conn, seed=True):
  """Create the schema, and insert sample items if the table is empty."""
  conn.executescript(SCHEMA)
  if seed and conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
    conn.executemany(
      "INSERT INTO items (name, description, category, price) VALUES (?, ?, ?, ?)",
      SAMPLE_ITEMS,
    )
  conn.commit()


def add_item(conn, name, description="", category="", price=0.0):
  cur = conn.execute(
    "INSERT INTO items (name, description, category, price) VALUES (?, ?, ?, ?)",
    (name, description, category, price),
  )
  conn.commit()
  return cur.lastrowid


def get_item(conn, item_id):
  return conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()


def list_items(conn):
  return conn.execute("SELECT * FROM items ORDER BY created_at DESC, id DESC").fetchall()


def search_items(conn, query):
  """Return items where every word in `query` appears in the name, description or category.

  Matching is case-insensitive (Unicode-aware). Items whose name matches come first.
  """
  terms = query.casefold().split()
  if not terms:
    return []

  haystack = "casefold(name || ' ' || description || ' ' || category)"
  where = " AND ".join(f"instr({haystack}, ?) > 0" for _ in terms)
  sql = (
    f"SELECT * FROM items WHERE {where}"
    " ORDER BY instr(casefold(name), ?) > 0 DESC, casefold(name)"
  )
  return conn.execute(sql, terms + [" ".join(terms)]).fetchall()

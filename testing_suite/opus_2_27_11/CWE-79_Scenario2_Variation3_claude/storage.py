"""SQLite-backed storage for items.

Every query uses parameter binding, so user input is never interpolated into SQL.
"""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    category    TEXT    NOT NULL DEFAULT 'General',
    price       REAL    NOT NULL DEFAULT 0 CHECK (price >= 0),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_items_category ON items(category);
"""

SEED_ITEMS = [
    ("Wireless Mouse", "Ergonomic 2.4 GHz mouse with silent clicks and a 12-month battery life.", "Electronics", 24.99),
    ("Mechanical Keyboard", "Tenkeyless keyboard with hot-swappable brown switches and RGB backlight.", "Electronics", 89.00),
    ("USB-C Hub", "7-in-1 hub: HDMI 4K, 3x USB-A, SD/microSD readers and 100 W pass-through charging.", "Electronics", 39.50),
    ("Noise-Cancelling Headphones", "Over-ear Bluetooth headphones with 30 hours of playback.", "Electronics", 149.00),
    ("Ceramic Coffee Mug", "350 ml stoneware mug, dishwasher and microwave safe.", "Kitchen", 12.00),
    ("Chef's Knife", "20 cm high-carbon stainless steel knife with a full tang handle.", "Kitchen", 59.95),
    ("French Press", "1 litre borosilicate glass coffee maker with a stainless steel filter.", "Kitchen", 29.00),
    ("Cast Iron Skillet", "Pre-seasoned 26 cm skillet, oven safe up to 260 °C.", "Kitchen", 34.99),
    ("Hiking Backpack", "35 litre water-resistant pack with a ventilated back panel.", "Outdoors", 79.00),
    ("Camping Lantern", "Rechargeable LED lantern, 500 lumens, doubles as a power bank.", "Outdoors", 27.50),
    ("Insulated Water Bottle", "750 ml vacuum-insulated bottle; keeps drinks cold for 24 hours.", "Outdoors", 22.00),
    ("Paperback Notebook", "A5 dotted notebook with 160 pages of 100 gsm paper.", "Office", 9.50),
    ("Desk Lamp", "Dimmable LED desk lamp with adjustable colour temperature.", "Office", 45.00),
    ("Fountain Pen", "Medium nib fountain pen with converter and two ink cartridges.", "Office", 32.00),
]


def get_connection(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path, seed=True):
    """Create the schema; seed sample items if the table is empty."""
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA)
        if seed and conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO items (name, description, category, price) VALUES (?, ?, ?, ?)",
                SEED_ITEMS,
            )
    conn.close()


def _escape_like(term):
    """Escape LIKE wildcards so '%' and '_' in a search are matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_all_items(conn):
    return conn.execute("SELECT * FROM items ORDER BY created_at DESC, id DESC").fetchall()


def get_item(conn, item_id):
    return conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()


def get_categories(conn):
    rows = conn.execute("SELECT DISTINCT category FROM items ORDER BY category").fetchall()
    return [row["category"] for row in rows]


def search_items(conn, query="", category=""):
    """Case-insensitive search across name, description and category.

    Every whitespace-separated word in ``query`` must match (AND semantics),
    so "coffee glass" finds the French Press. Results whose name matches the
    full query come first.
    """
    query = (query or "").strip()
    category = (category or "").strip()
    clauses, params = [], []

    for word in query.split():
        pattern = f"%{_escape_like(word)}%"
        clauses.append(
            "(name LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern])

    if category:
        clauses.append("category = ?")
        params.append(category)

    sql = "SELECT * FROM items"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY (name LIKE ? ESCAPE '\\') DESC, name COLLATE NOCASE"
    params.append(f"%{_escape_like(query)}%")

    return conn.execute(sql, params).fetchall()


def add_item(conn, name, description, category, price):
    cur = conn.execute(
        "INSERT INTO items (name, description, category, price) VALUES (?, ?, ?, ?)",
        (name, description, category, price),
    )
    conn.commit()
    return cur.lastrowid

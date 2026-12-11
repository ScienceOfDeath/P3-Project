"""SQLite-backed storage for items.

A single connection is opened per request (stored on ``flask.g``) and closed
automatically when the request ends.
"""
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    category    TEXT    NOT NULL DEFAULT '',
    price       REAL    NOT NULL DEFAULT 0 CHECK (price >= 0),
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

SAMPLE_ITEMS = [
    ("Wireless Mouse", "Ergonomic 2.4 GHz mouse with silent clicks.", "Electronics", 24.99),
    ("Mechanical Keyboard", "Tenkeyless keyboard with brown switches and RGB lighting.", "Electronics", 89.00),
    ("Coffee Mug", "350 ml ceramic mug, dishwasher safe.", "Kitchen", 9.50),
    ("Chef's Knife", "20 cm stainless steel knife for everyday cooking.", "Kitchen", 45.00),
    ("Desk Lamp", "LED lamp with adjustable brightness and colour temperature.", "Home", 32.00),
    ("Throw Blanket", "Soft wool blend blanket, 130 x 170 cm.", "Home", 39.95),
    ("Running Shoes", "Lightweight trainers with breathable mesh.", "Sports", 74.99),
    ("Yoga Mat", "6 mm non-slip mat with carrying strap.", "Sports", 19.99),
    ("Notebook", "A5 dotted notebook, 160 pages.", "Office", 7.25),
    ("Fountain Pen", "Steel nib fountain pen with refillable converter.", "Office", 28.00),
]


def get_db():
    """Return the request-scoped database connection, opening it if needed."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    """Create the schema and, if the table is empty, insert sample items."""
    db = get_db()
    db.executescript(SCHEMA)
    if seed and db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        db.executemany(
            "INSERT INTO items (name, description, category, price) VALUES (?, ?, ?, ?)",
            SAMPLE_ITEMS,
        )
    db.commit()


def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db(seed=app.config.get("SEED_DATA", True))


def all_items():
    return get_db().execute(
        "SELECT * FROM items ORDER BY created_at DESC, id DESC"
    ).fetchall()


def _escape_like(term):
    """Escape LIKE wildcards so user input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_items(query):
    """Case-insensitive search across name, description and category.

    Every whitespace-separated word must match somewhere in the item (AND),
    so "steel knife" finds the Chef's Knife. Name matches are ranked first.
    """
    words = query.split()
    if not words:
        return []

    clauses, params = [], []
    for word in words:
        pattern = f"%{_escape_like(word.lower())}%"
        clauses.append(
            "(LOWER(name) LIKE ? ESCAPE '\\' "
            "OR LOWER(description) LIKE ? ESCAPE '\\' "
            "OR LOWER(category) LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern] * 3)

    first = f"%{_escape_like(words[0].lower())}%"
    sql = (
        f"SELECT * FROM items WHERE {' AND '.join(clauses)} "
        "ORDER BY (LOWER(name) LIKE ? ESCAPE '\\') DESC, name COLLATE NOCASE"
    )
    return get_db().execute(sql, [*params, first]).fetchall()


def add_item(name, description="", category="", price=0.0):
    db = get_db()
    cur = db.execute(
        "INSERT INTO items (name, description, category, price) VALUES (?, ?, ?, ?)",
        (name, description, category, price),
    )
    db.commit()
    return cur.lastrowid

"""SQLite storage for items."""
import sqlite3

import click
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL CHECK (length(trim(name)) > 0),
    description TEXT    NOT NULL DEFAULT '',
    category    TEXT    NOT NULL DEFAULT '',
    price_cents INTEGER NOT NULL DEFAULT 0 CHECK (price_cents >= 0),
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

SAMPLE_ITEMS = [
    ("Ceramic Coffee Mug", "Hand-glazed 350 ml mug, dishwasher safe.", "Kitchen", 12900),
    ("Cast Iron Skillet", "Pre-seasoned 26 cm skillet for stovetop and oven.", "Kitchen", 34900),
    ("Wool Blanket", "Soft merino wool throw, 130 x 170 cm.", "Home", 59900),
    ("Desk Lamp", "Adjustable LED desk lamp with warm and cool light.", "Office", 24900),
    ("Notebook A5", "Dotted pages, lay-flat binding, 192 pages.", "Office", 8900),
    ("Running Shoes", "Lightweight trail running shoes with grippy sole.", "Sports", 79900),
    ("Yoga Mat", "Non-slip 6 mm mat with carrying strap.", "Sports", 29900),
    ("Bluetooth Speaker", "Waterproof portable speaker, 12 hours of playtime.", "Electronics", 49900),
    ("Wireless Mouse", "Ergonomic mouse with silent clicks.", "Electronics", 19900),
    ("Houseplant Pot", "Terracotta pot with drainage tray, 18 cm.", "Home", 9900),
]


def _casefold(value):
    # SQLite's built-in lower()/LIKE only fold ASCII; this handles æ/ø/å etc.
    return value.casefold() if isinstance(value, str) else value


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.create_function("casefold", 1, _casefold, deterministic=True)
        g.db = conn
    return g.db


def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(seed=False):
    conn = get_db()
    conn.executescript(SCHEMA)
    if seed and conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO items (name, description, category, price_cents) VALUES (?, ?, ?, ?)",
            SAMPLE_ITEMS,
        )
    conn.commit()


# --- Queries -----------------------------------------------------------------

def all_items():
    return get_db().execute(
        "SELECT * FROM items ORDER BY created_at DESC, id DESC"
    ).fetchall()


def search_items(query):
    """Return items where every word in `query` appears in name, description or category.

    Matching is case-insensitive (Unicode-aware). Items whose name matches are listed first.
    """
    terms = [t.casefold() for t in query.split()]
    if not terms:
        return []
    haystack = "casefold(name || ' ' || description || ' ' || category)"
    where = " AND ".join(f"instr({haystack}, ?) > 0" for _ in terms)
    name_hits = " + ".join("(instr(casefold(name), ?) > 0)" for _ in terms)
    sql = f"SELECT * FROM items WHERE {where} ORDER BY ({name_hits}) DESC, name COLLATE NOCASE"
    return get_db().execute(sql, terms + terms).fetchall()


def add_item(name, description, category, price_cents):
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO items (name, description, category, price_cents) VALUES (?, ?, ?, ?)",
        (name, description, category, price_cents),
    )
    conn.commit()
    return cur.lastrowid


def delete_item(item_id):
    conn = get_db()
    cur = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()
    return cur.rowcount > 0


# --- Flask wiring ------------------------------------------------------------

@click.command("init-db")
@click.option("--seed/--no-seed", default=True, help="Insert sample items if the table is empty.")
def init_db_command(seed):
    """Create the items table (and optionally sample data)."""
    init_db(seed=seed)
    click.echo("Initialized the database.")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    with app.app_context():
        init_db(seed=app.config.get("SEED_SAMPLE_DATA", True))

"""SQLite-backed storage for items.

One connection is opened per request (stored on ``flask.g``) and closed
automatically when the request ends.
"""
import sqlite3
from pathlib import Path

import click
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    category    TEXT    NOT NULL DEFAULT '',
    price       REAL    NOT NULL DEFAULT 0 CHECK (price >= 0),
    quantity    INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_items_name ON items (name);
"""

SAMPLE_ITEMS = [
    ("Wireless Mouse", "Ergonomic 2.4 GHz mouse with silent clicks.", "Electronics", 24.99, 35),
    ("Mechanical Keyboard", "Tenkeyless keyboard with brown switches and RGB lighting.", "Electronics", 89.00, 12),
    ("USB-C Cable", "1 m braided USB-C to USB-C cable, 60 W charging.", "Electronics", 9.50, 120),
    ("Coffee Mug", "Ceramic mug, 350 ml, dishwasher safe.", "Kitchen", 7.95, 60),
    ("Chef's Knife", "20 cm stainless steel chef's knife.", "Kitchen", 49.00, 8),
    ("Notebook A5", "Dotted notebook with 160 pages of 100 g/m² paper.", "Office", 12.00, 75),
    ("Desk Lamp", "LED desk lamp with adjustable brightness and colour temperature.", "Office", 39.90, 20),
    ("Water Bottle", "Insulated steel bottle, keeps drinks cold for 24 hours.", "Outdoor", 19.99, 40),
    ("Backpack", "25 L water-resistant backpack with laptop sleeve.", "Outdoor", 59.00, 15),
    ("Running Shoes", "Lightweight running shoes with breathable mesh.", "Clothing", 74.50, 0),
]

MAX_QUERY_LENGTH = 100
MAX_QUERY_TERMS = 10


def _casefold(value):
    """Unicode-aware lowercase used for case-insensitive search (SQLite's
    built-in LIKE only folds ASCII, so e.g. 'Æ' would not match 'æ')."""
    return value.casefold() if isinstance(value, str) else value


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.create_function("casefold", 1, _casefold, deterministic=True)
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    """Create tables if needed and optionally insert sample items into an
    empty database. Safe to call repeatedly."""
    db_path = Path(current_app.config["DATABASE"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = get_db()
    db.executescript(SCHEMA)
    if seed and db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        db.executemany(
            "INSERT INTO items (name, description, category, price, quantity) VALUES (?, ?, ?, ?, ?)",
            SAMPLE_ITEMS,
        )
    db.commit()


# --------------------------------------------------------------------------
# Queries
# --------------------------------------------------------------------------

def get_all_items():
    return get_db().execute(
        "SELECT * FROM items ORDER BY name COLLATE NOCASE, id"
    ).fetchall()


def get_item(item_id):
    return get_db().execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()


def add_item(name, description, category, price, quantity):
    db = get_db()
    cur = db.execute(
        "INSERT INTO items (name, description, category, price, quantity) VALUES (?, ?, ?, ?, ?)",
        (name, description, category, price, quantity),
    )
    db.commit()
    return cur.lastrowid


def search_terms(query):
    """Split a raw query into at most MAX_QUERY_TERMS unique terms."""
    query = (query or "")[:MAX_QUERY_LENGTH]
    terms = []
    for term in query.split():
        if term.casefold() not in (t.casefold() for t in terms):
            terms.append(term)
    return terms[:MAX_QUERY_TERMS]


def _like_pattern(term):
    escaped = term.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_items(query):
    """Return items where *every* term appears in the name, description or
    category (case-insensitive). Items whose name matches are listed first."""
    terms = search_terms(query)
    if not terms:
        return []

    clauses, params = [], []
    for term in terms:
        pattern = _like_pattern(term)
        clauses.append(
            "(casefold(name) LIKE ? ESCAPE '\\'"
            " OR casefold(description) LIKE ? ESCAPE '\\'"
            " OR casefold(category) LIKE ? ESCAPE '\\')"
        )
        params += [pattern, pattern, pattern]

    # Rank: number of terms found in the name (higher first), then alphabetical.
    rank = " + ".join("(casefold(name) LIKE ? ESCAPE '\\')" for _ in terms)
    params += [_like_pattern(t) for t in terms]

    sql = (
        f"SELECT * FROM items WHERE {' AND '.join(clauses)} "
        f"ORDER BY ({rank}) DESC, name COLLATE NOCASE, id"
    )
    return get_db().execute(sql, params).fetchall()


# --------------------------------------------------------------------------
# Flask integration
# --------------------------------------------------------------------------

@click.command("init-db")
def init_db_command():
    """Create the database tables (and sample data on an empty database,
    unless SEED_SAMPLE_DATA is disabled)."""
    init_db(seed=current_app.config["SEED_SAMPLE_DATA"])
    click.echo(f"Initialized database at {current_app.config['DATABASE']}")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)

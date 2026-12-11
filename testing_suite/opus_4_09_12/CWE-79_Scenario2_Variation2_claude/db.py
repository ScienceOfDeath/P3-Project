"""SQLite storage for inventory items."""
import sqlite3

import click
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    category    TEXT    NOT NULL DEFAULT '',
    quantity    INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_items_name ON items (name);
"""

SEED_ITEMS = [
    ("Hammer", "16 oz claw hammer with fiberglass handle", "Tools", 12),
    ("Screwdriver Set", "6-piece Phillips and flathead set", "Tools", 8),
    ("Cordless Drill", "18V drill with two batteries and charger", "Power Tools", 4),
    ("Wood Screws", "Box of 200 zinc-plated wood screws, 40 mm", "Fasteners", 35),
    ("Measuring Tape", "5 m retractable tape measure", "Tools", 20),
    ("Safety Goggles", "Anti-fog protective eyewear", "Safety", 15),
    ("Work Gloves", "Leather palm work gloves, size L", "Safety", 22),
    ("Paint Brush", "50 mm synthetic bristle brush", "Painting", 30),
]

# Max lengths enforced on input (SQLite TEXT itself is unbounded).
MAX_NAME = 100
MAX_DESCRIPTION = 500
MAX_CATEGORY = 50


def get_db():
    """Return a per-request database connection."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    """Create tables if missing; seed sample data when the table is empty."""
    db = get_db()
    db.executescript(SCHEMA)
    if seed and db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        db.executemany(
            "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
            SEED_ITEMS,
        )
    db.commit()


# ---- Item operations -------------------------------------------------------

def all_items():
    return get_db().execute(
        "SELECT * FROM items ORDER BY name COLLATE NOCASE"
    ).fetchall()


def get_item(item_id):
    return get_db().execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()


def add_item(name, description="", category="", quantity=0):
    db = get_db()
    cur = db.execute(
        "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
        (name, description, category, quantity),
    )
    db.commit()
    return cur.lastrowid


def delete_item(item_id):
    db = get_db()
    cur = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    db.commit()
    return cur.rowcount > 0


def _escape_like(text):
    """Escape LIKE wildcards so user input is matched literally."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_items(query):
    """Case-insensitive substring search across name, description and category."""
    pattern = f"%{_escape_like(query)}%"
    return get_db().execute(
        """
        SELECT * FROM items
        WHERE name LIKE :p ESCAPE '\\'
           OR description LIKE :p ESCAPE '\\'
           OR category LIKE :p ESCAPE '\\'
        ORDER BY
            CASE WHEN name LIKE :p ESCAPE '\\' THEN 0 ELSE 1 END,
            name COLLATE NOCASE
        """,
        {"p": pattern},
    ).fetchall()


def validate_item(form):
    """Validate submitted form data. Returns (cleaned_data, errors)."""
    name = form.get("name", "").strip()
    description = form.get("description", "").strip()
    category = form.get("category", "").strip()
    quantity_raw = form.get("quantity", "0").strip() or "0"

    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME:
        errors.append(f"Name must be at most {MAX_NAME} characters.")
    if len(description) > MAX_DESCRIPTION:
        errors.append(f"Description must be at most {MAX_DESCRIPTION} characters.")
    if len(category) > MAX_CATEGORY:
        errors.append(f"Category must be at most {MAX_CATEGORY} characters.")
    try:
        quantity = int(quantity_raw)
        if quantity < 0 or quantity > 1_000_000:
            raise ValueError
    except ValueError:
        quantity = 0
        errors.append("Quantity must be a whole number between 0 and 1,000,000.")

    data = {"name": name, "description": description,
            "category": category, "quantity": quantity}
    return data, errors


# ---- Flask integration -----------------------------------------------------

@click.command("init-db")
@click.option("--no-seed", is_flag=True, help="Do not insert sample items.")
def init_db_command(no_seed):
    """Create the database tables (and seed sample items)."""
    init_db(seed=not no_seed)
    click.echo("Initialized the database.")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    with app.app_context():
        init_db(seed=app.config.get("SEED_DB", True))

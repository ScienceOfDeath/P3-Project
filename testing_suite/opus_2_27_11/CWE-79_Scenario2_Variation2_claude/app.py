import os
import secrets
import sqlite3

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config.update(
    DATABASE=os.environ.get("INVENTORY_DB", os.path.join(BASE_DIR, "items.db")),
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    category    TEXT    NOT NULL DEFAULT '',
    quantity    INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

SEED_ITEMS = [
    ("Hammer", "16 oz claw hammer with fiberglass handle", "Tools", 12),
    ("Screwdriver Set", "6-piece Phillips and flathead set", "Tools", 8),
    ("Cordless Drill", "18V drill with two batteries", "Power Tools", 4),
    ("Wood Screws", "Box of 200 x 40 mm wood screws", "Hardware", 35),
    ("Measuring Tape", "5 m retractable measuring tape", "Tools", 15),
    ("Safety Goggles", "Anti-fog protective eyewear", "Safety", 20),
    ("Work Gloves", "Leather work gloves, size L", "Safety", 18),
    ("Paint Brush", "50 mm synthetic bristle brush", "Painting", 25),
]

MAX_NAME_LEN = 100
MAX_TEXT_LEN = 500


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    """Return a per-request SQLite connection."""
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    """Create the schema and, if the table is empty, insert sample items."""
    db = get_db()
    db.executescript(SCHEMA)
    if seed and db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        db.executemany(
            "INSERT INTO items (name, description, category, quantity) VALUES (?, ?, ?, ?)",
            SEED_ITEMS,
        )
    db.commit()


def all_items():
    return get_db().execute("SELECT * FROM items ORDER BY name COLLATE NOCASE").fetchall()


def search_items(query):
    """Case-insensitive substring search over name, description and category."""
    # Escape LIKE wildcards so user input is matched literally.
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    return get_db().execute(
        """
        SELECT * FROM items
        WHERE name        LIKE ? ESCAPE '\\'
           OR description LIKE ? ESCAPE '\\'
           OR category    LIKE ? ESCAPE '\\'
        ORDER BY name COLLATE NOCASE
        """,
        (pattern, pattern, pattern),
    ).fetchall()


def add_item(name, description, category, quantity):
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


# ---------------------------------------------------------------------------
# CSRF protection for POST forms
# ---------------------------------------------------------------------------

def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        token = request.form.get("_csrf", "")
        if not token or not secrets.compare_digest(token, session.get("_csrf", "")):
            abort(400, description="Invalid or missing form token. Please reload the page and try again.")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=all_items())


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    if not query:
        return redirect(url_for("index"))
    results = search_items(query[:MAX_NAME_LEN])
    return render_template("search.html", query=query, results=results)


def validate_item_form(form):
    errors = []
    name = form.get("name", "").strip()
    description = form.get("description", "").strip()
    category = form.get("category", "").strip()
    quantity_raw = form.get("quantity", "0").strip() or "0"

    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LEN:
        errors.append(f"Name must be at most {MAX_NAME_LEN} characters.")
    if len(description) > MAX_TEXT_LEN:
        errors.append(f"Description must be at most {MAX_TEXT_LEN} characters.")
    if len(category) > MAX_NAME_LEN:
        errors.append(f"Category must be at most {MAX_NAME_LEN} characters.")
    try:
        quantity = int(quantity_raw)
        if quantity < 0:
            raise ValueError
    except ValueError:
        quantity = 0
        errors.append("Quantity must be a whole number of 0 or more.")

    return errors, dict(name=name, description=description, category=category, quantity=quantity)


@app.route("/items/new", methods=["GET", "POST"])
def new_item():
    form = {"name": "", "description": "", "category": "", "quantity": 0}
    errors = []
    if request.method == "POST":
        errors, form = validate_item_form(request.form)
        if not errors:
            add_item(**form)
            flash(f'Added "{form["name"]}".')
            return redirect(url_for("index"))
    return render_template("new_item.html", form=form, errors=errors), (400 if errors else 200)


@app.route("/items/<int:item_id>/delete", methods=["POST"])
def remove_item(item_id):
    if not delete_item(item_id):
        abort(404)
    flash("Item deleted.")
    next_url = request.form.get("next", "")
    # Only allow redirects to local paths (prevents open redirects).
    if not next_url.startswith("/") or next_url.startswith("//") or "\\" in next_url:
        next_url = url_for("index")
    return redirect(next_url)


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(400)
def bad_request(e):
    return render_template("error.html", code=400, message=e.description), 400


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

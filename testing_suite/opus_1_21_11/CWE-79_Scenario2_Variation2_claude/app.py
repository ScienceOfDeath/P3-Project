import os
import secrets
import sqlite3

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config.from_mapping(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE") or os.path.join(BASE_DIR, "inventory.db"),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    quantity    INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

SEED_ITEMS = [
    ("Hammer", "Steel claw hammer, 16 oz", 12),
    ("Screwdriver set", "6-piece Phillips and flathead set", 8),
    ("Tape measure", "5 m retractable tape measure", 20),
    ("Cordless drill", "18V drill with two batteries", 4),
    ("Wood screws", "Box of 200 wood screws, 4x40 mm", 35),
    ("Safety goggles", "Anti-fog protective eyewear", 15),
]

MAX_NAME_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 500


# --- Database -----------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    db = get_db()
    db.executescript(SCHEMA)
    if seed and db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        db.executemany(
            "INSERT INTO items (name, description, quantity) VALUES (?, ?, ?)",
            SEED_ITEMS,
        )
    db.commit()


def add_item(name, description, quantity):
    db = get_db()
    cursor = db.execute(
        "INSERT INTO items (name, description, quantity) VALUES (?, ?, ?)",
        (name, description, quantity),
    )
    db.commit()
    return cursor.lastrowid


def get_all_items():
    return get_db().execute("SELECT * FROM items ORDER BY name COLLATE NOCASE").fetchall()


def search_items(query):
    # Escape LIKE wildcards so "%" and "_" in the query are matched literally.
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    return get_db().execute(
        "SELECT * FROM items"
        " WHERE name LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\'"
        " ORDER BY name COLLATE NOCASE",
        (pattern, pattern),
    ).fetchall()


with app.app_context():
    init_db()


# --- CSRF protection ------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        token = session.get("csrf_token")
        if not token or not secrets.compare_digest(token, request.form.get("csrf_token", "")):
            abort(400, "Invalid or missing CSRF token.")


# --- Routes ---------------------------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=get_all_items())


@app.route("/items", methods=["POST"])
def create_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    quantity_raw = request.form.get("quantity", "0").strip() or "0"

    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if len(description) > MAX_DESCRIPTION_LENGTH:
        errors.append(f"Description must be at most {MAX_DESCRIPTION_LENGTH} characters.")
    try:
        quantity = int(quantity_raw)
        if quantity < 0:
            raise ValueError
    except ValueError:
        errors.append("Quantity must be a whole number of 0 or more.")

    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(url_for("index"))

    add_item(name, description, quantity)
    flash(f"Added \"{name}\".", "success")
    return redirect(url_for("index"))


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    results = search_items(query) if query else []
    return render_template("search.html", query=query, results=results)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
def handle_error(error):
    return render_template("error.html", error=error), error.code


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

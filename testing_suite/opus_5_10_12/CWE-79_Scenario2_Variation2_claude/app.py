"""Inventory Search - a small Flask + SQLite application.

Run with:  py app.py            (or: flask --app app run)
"""

import os
import secrets
import sqlite3
from pathlib import Path

import click
from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

BASE_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = BASE_DIR / "schema.sql"

MAX_QUERY_LENGTH = 100
MAX_NAME_LENGTH = 100
MAX_CATEGORY_LENGTH = 50
MAX_DESCRIPTION_LENGTH = 1000
MAX_QUANTITY = 1_000_000

SAMPLE_ITEMS = [
    ("Hammer", "Steel claw hammer with rubber grip", "Tools", 12),
    ("Screwdriver set", "6-piece flat and Phillips screwdrivers", "Tools", 8),
    ("Cordless drill", "18V drill with two batteries and charger", "Power tools", 3),
    ("Wood screws", "Box of 200 countersunk wood screws, 4x40 mm", "Fasteners", 25),
    ("Wall plugs", "Nylon wall plugs for concrete and brick, 100 pcs", "Fasteners", 40),
    ("Measuring tape", "5 m measuring tape with locking button", "Tools", 15),
    ("LED bulb", "E27 LED bulb, 9W, warm white", "Electrical", 60),
    ("Extension cord", "3-way extension cord, 5 m", "Electrical", 10),
    ("Paint brush", "50 mm synthetic paint brush", "Painting", 30),
    ("Wall paint", "White matte interior wall paint, 10 L", "Painting", 6),
    ("Safety glasses", "Clear anti-scratch safety glasses", "Safety", 20),
    ("Work gloves", "Nitrile-coated work gloves, size 9", "Safety", 35),
]


# --------------------------------------------------------------------------- #
# Database helpers
# --------------------------------------------------------------------------- #
def _casefold(value):
    """SQL function used for Unicode-aware, case-insensitive matching.

    SQLite's built-in LOWER()/LIKE only handle ASCII, so e.g. 'Æ' would not
    match 'æ'. Registering Python's casefold fixes that.
    """
    return value.casefold() if isinstance(value, str) else value


def connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.create_function("CASEFOLD", 1, _casefold, deterministic=True)
    return conn


def get_db():
    """Return a connection bound to the current request (opened lazily)."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(db_path, seed=False, reset=False):
    """Create the schema (idempotent). Optionally wipe and/or seed data."""
    conn = connect(db_path)
    try:
        with conn:
            if reset:
                conn.execute("DROP TABLE IF EXISTS items")
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            if seed:
                (count,) = conn.execute("SELECT COUNT(*) FROM items").fetchone()
                if count == 0:
                    conn.executemany(
                        "INSERT INTO items (name, description, category, quantity) "
                        "VALUES (?, ?, ?, ?)",
                        SAMPLE_ITEMS,
                    )
    finally:
        conn.close()


def all_items():
    return get_db().execute(
        "SELECT id, name, description, category, quantity FROM items "
        "ORDER BY name COLLATE NOCASE, id"
    ).fetchall()


def search_items(query):
    """Return items where every word in `query` appears in name, description
    or category (case-insensitive). Uses only bound parameters, and instr()
    instead of LIKE so characters such as % and _ are matched literally."""
    terms = [t.casefold() for t in query.split()]
    if not terms:
        return []

    clause = (
        "(instr(CASEFOLD(name), ?) > 0 "
        "OR instr(CASEFOLD(description), ?) > 0 "
        "OR instr(CASEFOLD(category), ?) > 0)"
    )
    where = " AND ".join([clause] * len(terms))
    params = [term for term in terms for _ in range(3)]

    # Rank items whose name matches the first term above the rest.
    sql = (
        "SELECT id, name, description, category, quantity FROM items "
        f"WHERE {where} "
        "ORDER BY instr(CASEFOLD(name), ?) = 0, name COLLATE NOCASE, id"
    )
    return get_db().execute(sql, [*params, terms[0]]).fetchall()


def add_item(name, description, category, quantity):
    db = get_db()
    with db:
        cur = db.execute(
            "INSERT INTO items (name, description, category, quantity) "
            "VALUES (?, ?, ?, ?)",
            (name, description, category, quantity),
        )
    return cur.lastrowid


# --------------------------------------------------------------------------- #
# Validation & CSRF
# --------------------------------------------------------------------------- #
def validate_item_form(form):
    """Return (clean_data, errors)."""
    name = form.get("name", "").strip()
    description = form.get("description", "").strip()
    category = form.get("category", "").strip()
    quantity_raw = form.get("quantity", "").strip() or "0"

    errors = {}
    if not name:
        errors["name"] = "Name is required."
    elif len(name) > MAX_NAME_LENGTH:
        errors["name"] = f"Name must be at most {MAX_NAME_LENGTH} characters."

    if len(category) > MAX_CATEGORY_LENGTH:
        errors["category"] = f"Category must be at most {MAX_CATEGORY_LENGTH} characters."

    if len(description) > MAX_DESCRIPTION_LENGTH:
        errors["description"] = (
            f"Description must be at most {MAX_DESCRIPTION_LENGTH} characters."
        )

    quantity = 0
    try:
        quantity = int(quantity_raw)
        if not 0 <= quantity <= MAX_QUANTITY:
            raise ValueError
    except ValueError:
        errors["quantity"] = f"Quantity must be a whole number from 0 to {MAX_QUANTITY}."

    data = {
        "name": name,
        "description": description,
        "category": category,
        "quantity": quantity if "quantity" not in errors else quantity_raw,
    }
    return data, errors


def csrf_token():
    token = session.get("_csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def check_csrf():
    expected = session.get("_csrf_token")
    sent = request.form.get("csrf_token", "")
    if not expected or not secrets.compare_digest(expected, sent):
        abort(400, description="Invalid or missing form token. Please reload the page and try again.")


# --------------------------------------------------------------------------- #
# Application factory
# --------------------------------------------------------------------------- #
def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE", str(BASE_DIR / "inventory.db")),
        SEED_SAMPLE_DATA=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)

    # Make sure the database and schema exist before serving requests.
    init_db(app.config["DATABASE"], seed=app.config["SEED_SAMPLE_DATA"])

    app.teardown_appcontext(close_db)
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; script-src 'none'; frame-ancestors 'none'",
        )
        return response

    # ---- Routes ---------------------------------------------------------- #
    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html", items=all_items())

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()
        if not query:
            return redirect(url_for("index"))
        query = query[:MAX_QUERY_LENGTH]
        results = search_items(query)
        return render_template("search.html", query=query, results=results)

    @app.route("/items/new", methods=["GET", "POST"])
    def new_item():
        data = {"name": "", "description": "", "category": "", "quantity": 0}
        errors = {}
        if request.method == "POST":
            check_csrf()
            data, errors = validate_item_form(request.form)
            if not errors:
                add_item(**data)
                flash(f"Added “{data['name']}”.")
                return redirect(url_for("index"))
        status = 400 if errors else 200
        return render_template("new_item.html", data=data, errors=errors), status

    @app.errorhandler(400)
    def bad_request(err):
        return render_template("error.html", code=400, message=err.description), 400

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(500)
    def server_error(_err):
        return render_template("error.html", code=500, message="Something went wrong."), 500

    # ---- CLI ------------------------------------------------------------- #
    @app.cli.command("init-db")
    @click.option("--reset", is_flag=True, help="Delete all existing items first.")
    @click.option("--seed/--no-seed", default=False, help="Insert sample items if empty.")
    def init_db_command(reset, seed):
        """Create the database tables."""
        init_db(app.config["DATABASE"], seed=seed, reset=reset)
        click.echo(f"Database ready at {app.config['DATABASE']}")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )

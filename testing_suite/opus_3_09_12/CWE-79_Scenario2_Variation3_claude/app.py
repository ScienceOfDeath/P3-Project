import os
import re
import secrets

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from markupsafe import Markup, escape

import storage


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        # Set SECRET_KEY in the environment for production; the random fallback
        # means sessions/CSRF tokens reset whenever the server restarts.
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE") or os.path.join(app.instance_path, "items.db"),
        CURRENCY=os.environ.get("CURRENCY", "$"),
        SEED_SAMPLE_DATA=os.environ.get("SEED_SAMPLE_DATA", "1") != "0",
    )
    if test_config:
        app.config.update(test_config)

    storage.init_app(app)
    with app.app_context():
        storage.init_db(seed=app.config["SEED_SAMPLE_DATA"])

    register_helpers(app)
    register_routes(app)
    return app


# --------------------------------------------------------------------------
# Template helpers & CSRF protection
# --------------------------------------------------------------------------

def register_helpers(app):
    def csrf_token():
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_urlsafe(32)
        return session["_csrf_token"]

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            expected = session.get("_csrf_token")
            sent = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected, sent):
                abort(400, description="Invalid or missing form token. Please reload the page and try again.")

    @app.template_filter("highlight")
    def highlight(text, query):
        """Escape *text* and wrap occurrences of the search terms in <mark>."""
        terms = storage.search_terms(query)
        if not text or not terms:
            return escape(text)
        pattern = re.compile(
            "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)),
            re.IGNORECASE,
        )
        out, last = [], 0
        for m in pattern.finditer(text):
            out.append(escape(text[last:m.start()]))
            out.append(Markup("<mark>%s</mark>") % m.group(0))
            last = m.end()
        out.append(escape(text[last:]))
        return Markup("").join(out)

    @app.template_filter("money")
    def money(value):
        return f"{app.config['CURRENCY']}{value:,.2f}"

    app.jinja_env.globals["csrf_token"] = csrf_token


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

def parse_item_form(form):
    """Validate submitted item data. Returns (data, errors)."""
    errors = {}
    data = {
        "name": form.get("name", "").strip(),
        "description": form.get("description", "").strip(),
        "category": form.get("category", "").strip(),
        "price": form.get("price", "").strip(),
        "quantity": form.get("quantity", "").strip(),
    }

    if not data["name"]:
        errors["name"] = "Name is required."
    elif len(data["name"]) > 100:
        errors["name"] = "Name must be at most 100 characters."
    if len(data["description"]) > 1000:
        errors["description"] = "Description must be at most 1000 characters."
    if len(data["category"]) > 50:
        errors["category"] = "Category must be at most 50 characters."

    try:
        price = float(data["price"].replace(",", ".")) if data["price"] else 0.0
        if not (0 <= price < 1e9):  # also rejects nan/inf
            raise ValueError
        data["price"] = round(price, 2)
    except ValueError:
        errors["price"] = "Price must be a non-negative number."

    try:
        quantity = int(data["quantity"]) if data["quantity"] else 0
        if not (0 <= quantity < 1e9):
            raise ValueError
        data["quantity"] = quantity
    except ValueError:
        errors["quantity"] = "Quantity must be a non-negative whole number."

    return data, errors


def register_routes(app):
    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html", items=storage.get_all_items(), query="")

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()
        if not query:
            return redirect(url_for("index"))
        items = storage.search_items(query)
        return render_template("index.html", items=items, query=query)

    @app.route("/items/<int:item_id>", methods=["GET"])
    def item_detail(item_id):
        item = storage.get_item(item_id)
        if item is None:
            abort(404)
        return render_template("item.html", item=item)

    @app.route("/items/new", methods=["GET", "POST"])
    def new_item():
        data, errors = {}, {}
        if request.method == "POST":
            data, errors = parse_item_form(request.form)
            if not errors:
                item_id = storage.add_item(**data)
                flash(f"Added “{data['name']}”.")
                return redirect(url_for("item_detail", item_id=item_id))
        status = 400 if errors else 200
        return render_template("new_item.html", data=data, errors=errors), status

    @app.errorhandler(400)
    @app.errorhandler(404)
    def handle_error(error):
        return render_template("error.html", error=error), error.code


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

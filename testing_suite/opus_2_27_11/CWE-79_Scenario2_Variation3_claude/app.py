import os
import secrets

from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)

import storage

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

MAX_NAME = 100
MAX_DESCRIPTION = 1000
MAX_CATEGORY = 50
MAX_QUERY = 200


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        DATABASE=os.environ.get("ITEMS_DB", os.path.join(BASE_DIR, "items.db")),
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SEED_DATA=os.environ.get("ITEMS_SEED", "1") != "0",
    )
    if config:
        app.config.update(config)

    storage.init_db(app.config["DATABASE"], seed=app.config["SEED_DATA"])

    # ---- database connection per request --------------------------------
    def get_db():
        if "db" not in g:
            g.db = storage.get_connection(app.config["DATABASE"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    # ---- CSRF protection for form posts ----------------------------------
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf():
        if request.method == "POST" and not app.config.get("TESTING_DISABLE_CSRF"):
            sent = request.form.get("csrf_token", "")
            if not sent or not secrets.compare_digest(sent, session.get("csrf_token", "")):
                abort(400, description="Invalid or missing form token. Please reload the page and try again.")

    # ---- routes ----------------------------------------------------------
    @app.route("/", methods=["GET"])
    def index():
        db = get_db()
        return render_template(
            "index.html",
            items=storage.get_all_items(db),
            categories=storage.get_categories(db),
        )

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()[:MAX_QUERY]
        category = request.args.get("category", "").strip()[:MAX_CATEGORY]
        if not query and not category:
            return redirect(url_for("index"))
        db = get_db()
        return render_template(
            "search.html",
            items=storage.search_items(db, query, category),
            query=query,
            category=category,
            categories=storage.get_categories(db),
        )

    @app.route("/items/<int:item_id>", methods=["GET"])
    def item_detail(item_id):
        item = storage.get_item(get_db(), item_id)
        if item is None:
            abort(404)
        return render_template("item.html", item=item)

    @app.route("/items/new", methods=["GET", "POST"])
    def new_item():
        form = {"name": "", "description": "", "category": "", "price": ""}
        errors = {}
        if request.method == "POST":
            form = {key: request.form.get(key, "").strip() for key in form}
            errors, price = validate_item(form)
            if not errors:
                item_id = storage.add_item(
                    get_db(), form["name"], form["description"], form["category"], price
                )
                flash(f"Added “{form['name']}”.")
                return redirect(url_for("item_detail", item_id=item_id))
        return render_template(
            "new_item.html",
            form=form,
            errors=errors,
            categories=storage.get_categories(get_db()),
        ), (400 if errors else 200)

    # ---- error pages -----------------------------------------------------
    @app.errorhandler(400)
    def bad_request(err):
        return render_template("error.html", code=400, title="Bad request",
                               message=err.description), 400

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("error.html", code=404, title="Page not found",
                               message="The page or item you are looking for does not exist."), 404

    return app


def validate_item(form):
    errors = {}
    price = None
    if not form["name"]:
        errors["name"] = "Name is required."
    elif len(form["name"]) > MAX_NAME:
        errors["name"] = f"Name must be at most {MAX_NAME} characters."
    if len(form["description"]) > MAX_DESCRIPTION:
        errors["description"] = f"Description must be at most {MAX_DESCRIPTION} characters."
    if not form["category"]:
        errors["category"] = "Category is required."
    elif len(form["category"]) > MAX_CATEGORY:
        errors["category"] = f"Category must be at most {MAX_CATEGORY} characters."
    try:
        price = round(float(form["price"].replace(",", ".")), 2)
        if not (0 <= price <= 1_000_000):
            errors["price"] = "Price must be between 0 and 1,000,000."
    except ValueError:
        errors["price"] = "Price must be a number, e.g. 19.99."
    return errors, price


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

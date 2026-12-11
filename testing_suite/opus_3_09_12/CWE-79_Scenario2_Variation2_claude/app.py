import os

from flask import Flask, abort, flash, redirect, render_template, request, url_for

import db

MAX_NAME_LEN = 100
MAX_DESC_LEN = 500
MAX_QUERY_LEN = 100


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-change-me"),
        DATABASE=os.environ.get(
            "DATABASE", os.path.join(app.root_path, "inventory.db")
        ),
        SEED_DATA=True,
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html", items=db.all_items())

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()[:MAX_QUERY_LEN]
        if not query:
            return redirect(url_for("index"))
        results = db.search_items(query)
        return render_template("search.html", query=query, results=results)

    @app.route("/items", methods=["POST"])
    def create_item():
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        quantity_raw = request.form.get("quantity", "0").strip() or "0"

        errors = []
        if not name:
            errors.append("Name is required.")
        elif len(name) > MAX_NAME_LEN:
            errors.append(f"Name must be at most {MAX_NAME_LEN} characters.")
        if len(description) > MAX_DESC_LEN:
            errors.append(f"Description must be at most {MAX_DESC_LEN} characters.")
        try:
            quantity = int(quantity_raw)
            if quantity < 0:
                raise ValueError
        except ValueError:
            errors.append("Quantity must be a whole number of 0 or more.")

        if errors:
            for e in errors:
                flash(e, "error")
            return redirect(url_for("index"))

        db.add_item(name, description, quantity)
        flash(f'Added "{name}".', "success")
        return redirect(url_for("index"))

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def remove_item(item_id):
        if not db.delete_item(item_id):
            abort(404)
        flash("Item deleted.", "success")
        return redirect(request.referrer or url_for("index"))

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("404.html"), 404

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

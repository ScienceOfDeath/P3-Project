import os

from flask import Flask, flash, redirect, render_template, request, url_for

import storage

MAX_QUERY_LENGTH = 100


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-change-me"),
        DATABASE=os.path.join(app.instance_path, "items.db"),
        SEED_DATA=True,
    )
    if config:
        app.config.update(config)

    os.makedirs(app.instance_path, exist_ok=True)
    storage.init_app(app)

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html", items=storage.all_items(), query="")

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
        if not query:
            return redirect(url_for("index"))
        return render_template(
            "index.html", items=storage.search_items(query), query=query
        )

    @app.route("/items", methods=["POST"])
    def create_item():
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "").strip()
        price_raw = request.form.get("price", "").strip() or "0"

        errors = []
        if not name:
            errors.append("Name is required.")
        elif len(name) > 100:
            errors.append("Name must be at most 100 characters.")
        if len(description) > 500:
            errors.append("Description must be at most 500 characters.")
        if len(category) > 50:
            errors.append("Category must be at most 50 characters.")
        try:
            price = round(float(price_raw), 2)
            if not 0 <= price < 1_000_000:
                raise ValueError
        except ValueError:
            errors.append("Price must be a number between 0 and 999999.99.")

        if errors:
            for error in errors:
                flash(error, "error")
        else:
            storage.add_item(name, description, category, price)
            flash(f'Added "{name}".', "success")
        return redirect(url_for("index"))

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html"), 404

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

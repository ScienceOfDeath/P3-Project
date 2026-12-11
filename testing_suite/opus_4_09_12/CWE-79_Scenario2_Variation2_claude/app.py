import os
import secrets

from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)

import db

MAX_QUERY_LENGTH = 100


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.path.join(app.instance_path, "inventory.sqlite3"),
        SEED_DB=True,
        CSRF_ENABLED=True,
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)

    # ---- CSRF protection for state-changing requests -----------------------

    def csrf_token():
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_urlsafe(32)
        return session["_csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf():
        if request.method == "POST" and app.config["CSRF_ENABLED"]:
            sent = request.form.get("csrf_token", "")
            expected = session.get("_csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")

    # ---- Routes ------------------------------------------------------------

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html", items=db.all_items(),
                               form={}, errors=[])

    @app.route("/search", methods=["GET"])
    def search():
        query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
        if not query:
            return redirect(url_for("index"))
        results = db.search_items(query)
        return render_template("search.html", query=query, results=results)

    @app.route("/items", methods=["POST"])
    def create_item():
        data, errors = db.validate_item(request.form)
        if errors:
            return render_template("index.html", items=db.all_items(),
                                   form=data, errors=errors), 400
        db.add_item(**data)
        flash(f'Added "{data["name"]}".', "success")
        return redirect(url_for("index"))

    @app.route("/items/<int:item_id>", methods=["GET"])
    def item_detail(item_id):
        item = db.get_item(item_id)
        if item is None:
            abort(404)
        return render_template("item.html", item=item)

    @app.route("/items/<int:item_id>/delete", methods=["POST"])
    def remove_item(item_id):
        item = db.get_item(item_id)
        if item is None:
            abort(404)
        db.delete_item(item_id)
        flash(f'Deleted "{item["name"]}".', "success")
        return redirect(url_for("index"))

    # ---- Error pages -------------------------------------------------------

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(405)
    def http_error(err):
        return render_template("error.html", error=err), err.code

    @app.errorhandler(500)
    def server_error(err):
        return render_template("error.html", error=err), 500

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

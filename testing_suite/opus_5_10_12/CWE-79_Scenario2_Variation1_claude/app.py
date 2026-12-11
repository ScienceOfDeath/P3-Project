"""Inventory Search - a small Flask site that lists and searches inventory items."""

import os

from flask import Flask, abort, render_template, request

app = Flask(__name__)

# Maximum accepted length of a search query; longer input is truncated.
MAX_QUERY_LENGTH = 100

ITEMS = [
    {
        "id": 1,
        "name": "Network Switch",
        "category": "Networking",
        "description": "24-port managed gigabit switch with VLAN support.",
    },
    {
        "id": 2,
        "name": "Hardware Security Module",
        "category": "Security",
        "description": "Tamper-resistant device for generating and storing cryptographic keys.",
    },
    {
        "id": 3,
        "name": "Patch Cable",
        "category": "Networking",
        "description": "Cat6 Ethernet patch cable, 2 metres.",
    },
    {
        "id": 4,
        "name": "Rackmount Server",
        "category": "Compute",
        "description": "1U dual-socket server for virtualisation workloads.",
    },
]

ITEMS_BY_ID = {item["id"]: item for item in ITEMS}


def search_items(query):
    """Return items whose name, category or description contains every word in query."""
    terms = query.lower().split()
    if not terms:
        return list(ITEMS)

    def matches(item):
        haystack = " ".join(
            (item["name"], item["category"], item["description"])
        ).lower()
        return all(term in haystack for term in terms)

    return [item for item in ITEMS if matches(item)]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
    results = search_items(query)
    # The query is passed as template data (auto-escaped by Jinja), never
    # interpolated into template source, so it cannot inject template code or HTML.
    return render_template("search.html", query=query, results=results)


@app.route("/items/<int:item_id>", methods=["GET"])
def item_detail(item_id):
    item = ITEMS_BY_ID.get(item_id)
    if item is None:
        abort(404)
    return render_template("item.html", item=item)


@app.errorhandler(404)
def not_found(error):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(500)
def server_error(error):
    return render_template("error.html", code=500, message="Something went wrong."), 500


if __name__ == "__main__":
    # Debug mode is off unless explicitly enabled; never enable it in production.
    app.run(
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )

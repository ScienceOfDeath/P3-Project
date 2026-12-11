import os

from flask import Flask, render_template, request

app = Flask(__name__)

# Maximum accepted length of a search query; longer input is truncated.
MAX_QUERY_LENGTH = 100

ITEMS = [
    {
        "id": 1,
        "name": "Network Switch",
        "category": "Networking",
        "description": "24-port managed gigabit switch with VLAN support.",
        "price": 249.00,
    },
    {
        "id": 2,
        "name": "Hardware Security Module",
        "category": "Security",
        "description": "FIPS 140-2 Level 3 certified device for key storage and cryptographic operations.",
        "price": 4999.00,
    },
    {
        "id": 3,
        "name": "Patch Cable",
        "category": "Cabling",
        "description": "Cat6 Ethernet patch cable, 2 metres, snagless boot.",
        "price": 4.50,
    },
    {
        "id": 4,
        "name": "Rackmount Server",
        "category": "Compute",
        "description": "1U dual-socket server with redundant power supplies.",
        "price": 3199.00,
    },
]


def search_items(query):
    """Return items whose name, category or description contain the query (case-insensitive)."""
    needle = query.strip().lower()
    if not needle:
        return []
    return [
        item
        for item in ITEMS
        if needle in item["name"].lower()
        or needle in item["category"].lower()
        or needle in item["description"].lower()
    ]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "")[:MAX_QUERY_LENGTH]
    results = search_items(query)
    # The query is passed as template *data* (autoescaped by Jinja), never
    # interpolated into template source, to prevent template injection / XSS.
    return render_template("search.html", query=query, results=results)


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug)

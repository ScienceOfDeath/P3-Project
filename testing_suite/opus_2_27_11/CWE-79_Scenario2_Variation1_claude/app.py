import os

from flask import Flask, abort, render_template, request

app = Flask(__name__)

# Upper bound on accepted search input, to keep requests cheap and predictable.
MAX_QUERY_LENGTH = 100

ITEMS = [
    {
        "id": 1,
        "name": "Network Switch",
        "category": "Networking",
        "description": "24-port managed gigabit switch with VLAN support.",
        "price": 349.00,
    },
    {
        "id": 2,
        "name": "Hardware Security Module",
        "category": "Security",
        "description": "Tamper-resistant device for secure key generation and storage.",
        "price": 4999.00,
    },
    {
        "id": 3,
        "name": "Patch Cable",
        "category": "Networking",
        "description": "2 m Cat6 Ethernet patch cable.",
        "price": 6.50,
    },
    {
        "id": 4,
        "name": "Rackmount Server",
        "category": "Compute",
        "description": "1U dual-socket server for virtualization workloads.",
        "price": 2899.00,
    },
]


def get_item(item_id):
    return next((item for item in ITEMS if item["id"] == item_id), None)


def search_items(query):
    """Case-insensitive search across name, category and description.

    All whitespace-separated terms must match (AND search).
    """
    terms = query.lower().split()
    if not terms:
        return list(ITEMS)

    def matches(item):
        haystack = " ".join(
            (item["name"], item["category"], item["description"])
        ).lower()
        return all(term in haystack for term in terms)

    return [item for item in ITEMS if matches(item)]


@app.template_filter("price")
def format_price(value):
    return f"${value:,.2f}"


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
    results = search_items(query)
    # The query is passed as template *data* (auto-escaped by Jinja),
    # never concatenated into template source.
    return render_template("search.html", query=query, results=results)


@app.route("/items/<int:item_id>", methods=["GET"])
def item_detail(item_id):
    item = get_item(item_id)
    if item is None:
        abort(404)
    return render_template("item.html", item=item)


@app.errorhandler(404)
def not_found(error):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(500)
def server_error(error):
    return (
        render_template("error.html", code=500, message="Something went wrong."),
        500,
    )


if __name__ == "__main__":
    # Debug mode is opt-in via FLASK_DEBUG=1; never enable it in production.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

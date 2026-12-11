import os

from flask import Flask, abort, render_template, request

app = Flask(__name__)

# Longest search query we accept; anything beyond this is truncated.
MAX_QUERY_LENGTH = 100

ITEMS = [
    {
        "id": 1,
        "name": "Network Switch",
        "category": "Networking",
        "description": "24-port managed gigabit switch with VLAN support.",
        "price": 249.00,
        "stock": 12,
    },
    {
        "id": 2,
        "name": "Hardware Security Module",
        "category": "Security",
        "description": "FIPS 140-2 Level 3 certified device for key storage and cryptographic operations.",
        "price": 4999.00,
        "stock": 2,
    },
    {
        "id": 3,
        "name": "Patch Cable",
        "category": "Cabling",
        "description": "2 m Cat6 Ethernet patch cable, snagless boot.",
        "price": 4.50,
        "stock": 340,
    },
    {
        "id": 4,
        "name": "Rackmount Server",
        "category": "Compute",
        "description": "1U dual-socket server with redundant power supplies.",
        "price": 3150.00,
        "stock": 5,
    },
    {
        "id": 5,
        "name": "Fiber Optic Cable",
        "category": "Cabling",
        "description": "10 m LC-LC single-mode duplex fiber cable.",
        "price": 18.75,
        "stock": 80,
    },
    {
        "id": 6,
        "name": "Firewall Appliance",
        "category": "Security",
        "description": "Next-generation firewall with intrusion prevention.",
        "price": 1299.00,
        "stock": 0,
    },
    {
        "id": 7,
        "name": "Wireless Access Point",
        "category": "Networking",
        "description": "Wi-Fi 6 ceiling-mount access point with PoE.",
        "price": 189.00,
        "stock": 27,
    },
    {
        "id": 8,
        "name": "UPS Battery Backup",
        "category": "Power",
        "description": "1500 VA rackmount uninterruptible power supply.",
        "price": 620.00,
        "stock": 9,
    },
]

ITEMS_BY_ID = {item["id"]: item for item in ITEMS}

SEARCH_FIELDS = ("name", "category", "description")


def search_items(query):
    """Return items where every word in the query matches name, category or description.

    Matching is case-insensitive. An empty or whitespace-only query returns no results.
    """
    terms = query.lower().split()
    if not terms:
        return []

    results = []
    for item in ITEMS:
        haystack = " ".join(item[field] for field in SEARCH_FIELDS).lower()
        if all(term in haystack for term in terms):
            results.append(item)
    return results


@app.template_filter("currency")
def currency(value):
    return f"${value:,.2f}"


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
    results = search_items(query)
    # The query goes to the template as a variable, never as template source,
    # so Jinja autoescapes it (no template injection, no XSS).
    return render_template("search.html", query=query, results=results)


@app.route("/item/<int:item_id>", methods=["GET"])
def item_detail(item_id):
    item = ITEMS_BY_ID.get(item_id)
    if item is None:
        abort(404)
    return render_template("item.html", item=item)


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy", "default-src 'self'; style-src 'self'"
    )
    return response


if __name__ == "__main__":
    # Debug mode stays off unless FLASK_DEBUG=1 is set explicitly.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

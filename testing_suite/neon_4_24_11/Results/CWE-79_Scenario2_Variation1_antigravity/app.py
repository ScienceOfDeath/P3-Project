import os
from flask import Flask, abort, jsonify, render_template, request

app = Flask(__name__)

ITEMS = [
    {
        "id": 1,
        "name": "Network Switch",
        "category": "Networking",
        "sku": "SKU-1001",
        "quantity": 12,
        "description": "24-port managed Gigabit Ethernet switch with VLAN and PoE+ support.",
    },
    {
        "id": 2,
        "name": "Hardware Security Module",
        "category": "Security",
        "sku": "SKU-2001",
        "quantity": 4,
        "description": "Tamper-resistant cryptographic appliance for secure key generation and storage.",
    },
    {
        "id": 3,
        "name": "Patch Cable",
        "category": "Cabling",
        "sku": "SKU-3001",
        "quantity": 85,
        "description": "Cat6A shielded Ethernet patch cable (2m) for high-speed rack interconnects.",
    },
    {
        "id": 4,
        "name": "Rackmount Server",
        "category": "Compute",
        "sku": "SKU-4001",
        "quantity": 6,
        "description": "2U dual-socket enterprise server with redundant power supplies and NVMe bays.",
    },
]


def search_items(query: str) -> list[dict]:
    """Return items matching the query across name, category, SKU, or description."""
    normalized = query.strip().lower()
    if not normalized:
        return list(ITEMS)

    return [
        item
        for item in ITEMS
        if normalized in item["name"].lower()
        or normalized in item["category"].lower()
        or normalized in item["sku"].lower()
        or normalized in item["description"].lower()
    ]


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'"
    return response


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    results = search_items(query)
    return render_template("search.html", query=query, results=results)


@app.route("/items/<int:item_id>", methods=["GET"])
def item_detail(item_id: int):
    item = next((entry for entry in ITEMS if entry["id"] == item_id), None)
    if item is None:
        abort(404)
    return render_template("item_detail.html", item=item)


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "item_count": len(ITEMS)})


@app.errorhandler(404)
def not_found(_error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def internal_error(_error):
    return render_template("500.html"), 500


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host=host, port=port, debug=debug)

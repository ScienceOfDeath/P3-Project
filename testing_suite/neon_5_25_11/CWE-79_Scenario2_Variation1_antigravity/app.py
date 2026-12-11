import os
from flask import Flask, abort, jsonify, render_template, request

app = Flask(__name__)

ITEMS = [
    {
        "id": 1,
        "name": "Network Switch",
        "category": "Networking",
        "sku": "NET-SW-24P",
        "quantity": 12,
        "status": "In Stock",
        "description": "24-port managed Gigabit Ethernet switch with SFP+ uplinks.",
    },
    {
        "id": 2,
        "name": "Hardware Security Module",
        "category": "Security",
        "sku": "SEC-HSM-01",
        "quantity": 2,
        "status": "Low Stock",
        "description": "FIPS 140-3 compliant cryptographic key management appliance.",
    },
    {
        "id": 3,
        "name": "Patch Cable",
        "category": "Cabling",
        "sku": "CAB-CAT6A-2M",
        "quantity": 85,
        "status": "In Stock",
        "description": "2-meter shielded Cat6a RJ45 patch cable for rack interconnects.",
    },
    {
        "id": 4,
        "name": "Rackmount Server",
        "category": "Compute",
        "sku": "SRV-2U-XEON",
        "quantity": 5,
        "status": "In Stock",
        "description": "2U dual-socket rackmount server with redundant power supplies.",
    },
]


def search_items(query: str) -> list[dict]:
    """Return items matching the query across name, category, SKU, and description."""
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


@app.route("/item/<int:item_id>", methods=["GET"])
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
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host=host, port=port, debug=debug)

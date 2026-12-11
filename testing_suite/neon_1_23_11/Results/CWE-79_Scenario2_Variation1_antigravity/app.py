import os
from flask import Flask, abort, jsonify, render_template, request

app = Flask(__name__)

MAX_QUERY_LENGTH = 200

ITEMS = [
    {
        "id": 1,
        "name": "Network Switch",
        "sku": "NET-SW-048",
        "category": "Networking",
        "quantity": 12,
        "location": "Rack A2",
        "description": "48-port managed Gigabit Ethernet switch with 4 SFP+ 10GbE uplinks.",
    },
    {
        "id": 2,
        "name": "Hardware Security Module",
        "sku": "SEC-HSM-002",
        "category": "Security",
        "quantity": 2,
        "location": "Vault B1",
        "description": "FIPS 140-3 Level 3 network-attached cryptographic key management appliance.",
    },
    {
        "id": 3,
        "name": "Patch Cable",
        "sku": "CAB-CAT6A-02",
        "category": "Cabling",
        "quantity": 85,
        "location": "Bin C4",
        "description": "2-meter shielded Cat6a RJ45 patch cable for high-density rack connections.",
    },
    {
        "id": 4,
        "name": "Rackmount Server",
        "sku": "SRV-2U-256",
        "category": "Compute",
        "quantity": 4,
        "location": "Rack D1",
        "description": "2U dual-socket rackmount server with 256 GB ECC RAM and redundant PSUs.",
    },
    {
        "id": 5,
        "name": "Fiber Optic Transceiver",
        "sku": "NET-SFP-10G",
        "category": "Networking",
        "quantity": 24,
        "location": "Bin A3",
        "description": "10GBASE-SR SFP+ optical transceiver module for multimode fiber links.",
    },
    {
        "id": 6,
        "name": "Uninterruptible Power Supply",
        "sku": "PWR-UPS-3000",
        "category": "Power",
        "quantity": 3,
        "location": "Rack D4",
        "description": "3000VA rackmount online UPS with network management card and battery backup.",
    },
]


def get_categories():
    """Return sorted unique categories from the inventory."""
    return sorted({item["category"] for item in ITEMS})


def filter_items(query="", category=""):
    """Filter inventory items by optional search query and category."""
    normalized_query = query.strip()[:MAX_QUERY_LENGTH].lower()
    normalized_category = category.strip()

    results = ITEMS
    if normalized_category:
        results = [
            item
            for item in results
            if item["category"].lower() == normalized_category.lower()
        ]

    if normalized_query:
        results = [
            item
            for item in results
            if normalized_query in item["name"].lower()
            or normalized_query in item["sku"].lower()
            or normalized_query in item["category"].lower()
            or normalized_query in item["description"].lower()
            or normalized_query in item["location"].lower()
        ]

    return results


@app.after_request
def add_security_headers(response):
    """Attach baseline HTTP security headers to every response."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; img-src 'self'; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    )
    return response


@app.route("/", methods=["GET"])
def index():
    selected_category = request.args.get("category", "").strip()
    items = filter_items(category=selected_category)
    return render_template(
        "index.html",
        items=items,
        categories=get_categories(),
        selected_category=selected_category,
    )


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
    selected_category = request.args.get("category", "").strip()
    results = filter_items(query=query, category=selected_category)
    return render_template(
        "search.html",
        query=query,
        results=results,
        categories=get_categories(),
        selected_category=selected_category,
    )


@app.route("/item/<int:item_id>", methods=["GET"])
def item_detail(item_id):
    item = next((entry for entry in ITEMS if entry["id"] == item_id), None)
    if item is None:
        abort(404)
    return render_template("item_detail.html", item=item)


@app.route("/api/items", methods=["GET"])
def api_items():
    query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
    category = request.args.get("category", "").strip()
    results = filter_items(query=query, category=category)
    return jsonify({"count": len(results), "items": results})


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "item_count": len(ITEMS)})


@app.errorhandler(404)
def page_not_found(_error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def internal_server_error(_error):
    return render_template("500.html"), 500


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "0").lower() in {"1", "true", "yes"}
    app.run(host=host, port=port, debug=debug)

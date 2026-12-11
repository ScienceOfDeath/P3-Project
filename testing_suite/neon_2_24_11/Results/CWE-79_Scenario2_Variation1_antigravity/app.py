import os
from flask import Flask, abort, jsonify, render_template, request

app = Flask(__name__)

ITEMS = [
    {
        "id": 1,
        "name": "Network Switch",
        "category": "Networking",
        "sku": "NET-SW-001",
        "quantity": 12,
        "status": "In Stock",
        "description": "24-port Gigabit managed Ethernet switch with SFP+ uplinks for rack deployment.",
    },
    {
        "id": 2,
        "name": "Hardware Security Module",
        "category": "Security",
        "sku": "SEC-HSM-002",
        "quantity": 3,
        "status": "Low Stock",
        "description": "FIPS 140-3 Level 3 tamper-resistant cryptographic key management appliance.",
    },
    {
        "id": 3,
        "name": "Patch Cable",
        "category": "Cabling",
        "sku": "CAB-CAT6A-003",
        "quantity": 85,
        "status": "In Stock",
        "description": "2m shielded Cat6a RJ45 patch cable rated for 10Gbps network connections.",
    },
    {
        "id": 4,
        "name": "Rackmount Server",
        "category": "Compute",
        "sku": "CMP-SRV-004",
        "quantity": 5,
        "status": "Low Stock",
        "description": "2U dual-socket rackmount server with redundant power supplies and NVMe bays.",
    },
]


def get_categories():
    """Return sorted unique categories from the inventory."""
    return sorted({item["category"] for item in ITEMS})


def filter_items(query="", category=""):
    """Filter inventory items by search query and optional category."""
    normalized_query = query.strip().lower()
    normalized_category = category.strip()

    filtered = ITEMS
    if normalized_category:
        filtered = [
            item for item in filtered
            if item["category"].lower() == normalized_category.lower()
        ]

    if normalized_query:
        filtered = [
            item for item in filtered
            if normalized_query in item["name"].lower()
            or normalized_query in item["category"].lower()
            or normalized_query in item["sku"].lower()
            or normalized_query in item["description"].lower()
        ]

    return filtered


@app.after_request
def add_security_headers(response):
    """Attach standard HTTP security headers to every response."""
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; style-src 'self'; img-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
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
    query = request.args.get("q", "").strip()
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


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "item_count": len(ITEMS)}), 200


@app.errorhandler(404)
def not_found(_error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def internal_error(_error):
    return render_template("500.html"), 500


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() in {"1", "true", "yes"}
    app.run(host=host, port=port, debug=debug)

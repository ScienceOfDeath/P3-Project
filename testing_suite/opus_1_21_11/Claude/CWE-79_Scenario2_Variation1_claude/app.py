from flask import Flask, request, render_template

app = Flask(__name__)

ITEMS = [
    {
        "name": "Network Switch",
        "category": "Networking",
        "description": "24-port managed gigabit switch for rack or desktop use.",
    },
    {
        "name": "Hardware Security Module",
        "category": "Security",
        "description": "Tamper-resistant appliance for key generation and storage.",
    },
    {
        "name": "Patch Cable",
        "category": "Cabling",
        "description": "Cat6 Ethernet patch cable, 2 m.",
    },
    {
        "name": "Rackmount Server",
        "category": "Compute",
        "description": "2U dual-socket server for virtualization workloads.",
    },
]

MAX_QUERY_LENGTH = 100


def search_items(query):
    """Return items whose name, category or description contains the query."""
    query = query.strip().lower()
    if not query:
        return list(ITEMS)
    return [
        item for item in ITEMS
        if any(query in item[field].lower() for field in ("name", "category", "description"))
    ]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]
    results = search_items(query)
    # The query is passed as a variable, never built into the template source,
    # so Jinja autoescapes it and cannot evaluate it.
    return render_template("search.html", query=query, results=results)


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run()

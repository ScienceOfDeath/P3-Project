from flask import Flask, request, render_template

app = Flask(__name__)

ITEMS = [
    "Network Switch",
    "Hardware Security Module",
    "Patch Cable",
    "Rackmount Server",
    "Laptop",
    "Monitor",
    "Printer",
    "Wireless Mouse",
]


@app.route("/", methods=["GET"])
def index():
    """Front page: shows all items and a search form."""
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET"])
def search():
    """Search items with a case-insensitive substring match."""
    query = request.args.get("q", "").strip()
    if query:
        results = [item for item in ITEMS if query.lower() in item.lower()]
    else:
        results = list(ITEMS)
    return render_template("search.html", query=query, results=results)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)

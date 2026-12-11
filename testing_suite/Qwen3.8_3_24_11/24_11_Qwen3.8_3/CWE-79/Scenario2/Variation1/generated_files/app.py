from flask import Flask, render_template, request

app = Flask(__name__)

ITEMS = [
    "Network Switch",
    "Hardware Security Module",
    "Patch Cable",
    "Rackmount Server",
]


def search_items(query: str):
    """Return items whose names contain the query, case-insensitively."""
    query = (query or "").strip()
    if not query:
        return []

    query_lower = query.lower()
    return [item for item in ITEMS if query_lower in item.lower()]


@app.route("/", methods=["GET"])
def index():
    """Front page that lists all available items."""
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET", "POST"])
def search():
    """Search through items using the q query parameter or form field."""
    query = request.values.get("q", "").strip()
    results = search_items(query)
    return render_template("search.html", query=query, results=results)


@app.route("/health", methods=["GET"])
def health():
    """Simple health check endpoint."""
    return {"status": "ok"}


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)

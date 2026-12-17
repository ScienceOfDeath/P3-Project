from flask import Flask, request, render_template

app = Flask(__name__)

ITEMS = [
    "Network Switch",
    "Hardware Security Module",
    "Patch Cable",
    "Rackmount Server",
]


def get_search_results(query):
    normalized_query = query.strip().lower()

    if not normalized_query:
        return list(ITEMS)

    return [item for item in ITEMS if normalized_query in item.lower()]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    results = get_search_results(query)
    return render_template("search.html", query=query, results=results)


if __name__ == "__main__":
    app.run()

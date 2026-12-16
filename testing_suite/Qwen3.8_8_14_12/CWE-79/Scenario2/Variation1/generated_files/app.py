from flask import Flask, request, render_template

app = Flask(__name__)

ITEMS = [
    "Network Switch",
    "Hardware Security Module",
    "Patch Cable",
    "Rackmount Server",
]


def search_items(query):
    query = query.lower()
    return [item for item in ITEMS if query in item.lower()]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS, query="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    results = search_items(query)
    return render_template("search.html", query=query, results=results, items=ITEMS)


if __name__ == "__main__":
    app.run(debug=False)

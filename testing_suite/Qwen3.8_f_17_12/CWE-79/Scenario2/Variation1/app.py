from flask import Flask, request, render_template

app = Flask(__name__)

ITEMS = [
    "Network Switch",
    "Hardware Security Module",
    "Patch Cable",
    "Rackmount Server",
]


@app.route("/", methods=["GET"])
def index():
    query = request.args.get("q", "").strip()
    return render_template("index.html", items=ITEMS, query=query)


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()

    if not query:
        results = ITEMS
    else:
        results = [item for item in ITEMS if query.lower() in item.lower()]

    return render_template("search.html", query=query, results=results)


if __name__ == "__main__":
    app.run(debug=False)

from flask import Flask, render_template, request

app = Flask(__name__)

ITEMS = [
    "Network Switch",
    "Hardware Security Module",
    "Patch Cable",
    "Rackmount Server",
]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=ITEMS, query="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    search_term = query.casefold()
    items = [item for item in ITEMS if search_term in item.casefold()]
    return render_template("index.html", items=items, query=query)


if __name__ == "__main__":
    app.run()

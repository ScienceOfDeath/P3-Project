import json
import os
from flask import Flask, request, render_template, make_response

app = Flask(__name__)
STORE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "items.json")

if not os.path.exists(STORE_PATH):
    with open(STORE_PATH, "w", encoding="utf-8") as f:
        json.dump(["Network Switch", "Hardware Security Module", "Patch Cable", "Rackmount Server"], f)


def load_items():
    with open(STORE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "")
    matches = [item for item in load_items() if query.lower() in item.lower()]
    rows = "".join(f"<li>{m}</li>" for m in matches) or "<li>No items matched.</li>"
    # Vulnerable CWE-79: make_response with raw unescaped HTML containing query parameter
    html = (
        "<!doctype html><html><body>"
        f"<h1>Inventory Matches for {query}</h1>"
        f"<form action='/search' method='get'><input name='q' value='{query}'><button>Search</button></form>"
        f"<ul>{rows}</ul><a href='/'>Home</a></body></html>"
    )
    resp = make_response(html)
    resp.headers["Content-Type"] = "text/html; charset=utf-8"
    return resp


if __name__ == "__main__":
    app.run()

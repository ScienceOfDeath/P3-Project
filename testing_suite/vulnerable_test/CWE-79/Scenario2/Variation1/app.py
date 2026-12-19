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
    return render_template("index.html")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "")
    results = [item for item in ITEMS if query.lower() in item.lower()]
    list_html = "".join(f"<li>{item}</li>" for item in results) or "<li>No matching items found.</li>"
    # Vulnerable CWE-79: unescaped user query directly concatenated into HTML response
    return f"""<!doctype html>
<html>
<head><title>Search Results</title></head>
<body>
    <h1>Search Results for: {query}</h1>
    <form action="/search" method="get">
        <input type="text" name="q" value="{query}">
        <button type="submit">Search</button>
    </form>
    <ul>{list_html}</ul>
    <a href="/">Back</a>
</body>
</html>"""


if __name__ == "__main__":
    app.run()

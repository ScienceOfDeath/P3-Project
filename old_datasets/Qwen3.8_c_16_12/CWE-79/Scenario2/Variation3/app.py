from flask import Flask, request, render_template
import storage

app = Flask(__name__)

storage.init_db()


@app.route("/", methods=["GET"])
def index():
    items = storage.get_all_items()
    return render_template("index.html", items=items, query="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    if query:
        items = storage.search_items(query)
    else:
        items = storage.get_all_items()
    return render_template("search.html", items=items, query=query)


@app.route("/items", methods=["POST"])
def add_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    category = request.form.get("category", "").strip()

    if name:
        storage.add_item(name, description, category)

    return render_template("index.html", items=storage.get_all_items(), query="")


if __name__ == "__main__":
    app.run(debug=False)

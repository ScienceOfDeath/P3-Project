from flask import Flask, request, render_template
import json
import os

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
ITEMS_FILE = os.path.join(DATA_DIR, "items.json")

DEFAULT_ITEMS = [
    {
        "id": 1,
        "name": "Wireless Mouse",
        "description": "A compact 2.4 GHz mouse for everyday desktop use.",
        "category": "electronics",
        "price": 24.99,
        "tags": ["peripheral", "office"]
    },
    {
        "id": 2,
        "name": "Mechanical Keyboard",
        "description": "A tenkeyless keyboard with tactile switches.",
        "category": "electronics",
        "price": 89.00,
        "tags": ["peripheral", "gaming", "office"]
    },
    {
        "id": 3,
        "name": "Notebook",
        "description": "A dotted grid notebook for planning and brainstorming.",
        "category": "stationery",
        "price": 6.50,
        "tags": ["paper", "planning"]
    },
    {
        "id": 4,
        "name": "Desk Lamp",
        "description": "An adjustable LED lamp with warm and cool lighting.",
        "category": "office",
        "price": 32.75,
        "tags": ["lighting", "workspace"]
    },
    {
        "id": 5,
        "name": "Coffee Mug",
        "description": "A ceramic mug for keeping drinks warm.",
        "category": "kitchen",
        "price": 12.00,
        "tags": ["drinkware", "breakfast"]
    }
]


def save_items(items):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(ITEMS_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)


def load_items():
    os.makedirs(DATA_DIR, exist_ok=True)

    if not os.path.exists(ITEMS_FILE):
        save_items(DEFAULT_ITEMS)
        return DEFAULT_ITEMS

    try:
        with open(ITEMS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        if not isinstance(data, list):
            raise ValueError("Items file must contain a JSON list.")

        return [item for item in data if isinstance(item, dict)]
    except (json.JSONDecodeError, OSError, ValueError):
        try:
            save_items(DEFAULT_ITEMS)
        except OSError:
            return DEFAULT_ITEMS
        return DEFAULT_ITEMS


def item_matches(item, query):
    q = query.lower()

    tags = item.get("tags", [])
    if isinstance(tags, list):
        tag_text = " ".join(str(tag) for tag in tags)
    else:
        tag_text = str(tags)

    searchable = [
        str(item.get("name", "")),
        str(item.get("description", "")),
        str(item.get("category", "")),
        tag_text
    ]

    return any(q in field.lower() for field in searchable)


@app.route("/", methods=["GET"])
def index():
    items = load_items()
    return render_template("index.html", items=items, query="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    items = load_items()

    if query:
        results = [item for item in items if item_matches(item, query)]
    else:
        results = items

    return render_template(
        "search.html",
        items=results,
        query=query,
        total_items=len(items)
    )


if __name__ == "__main__":
    app.run()

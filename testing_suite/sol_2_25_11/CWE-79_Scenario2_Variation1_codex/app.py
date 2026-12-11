from flask import Flask, render_template, request

app = Flask(__name__)

ITEMS = [
    {
        "name": "Network Switch",
        "category": "Networking",
        "description": "Connects devices on a local network.",
    },
    {
        "name": "Hardware Security Module",
        "category": "Security",
        "description": "Protects cryptographic keys in dedicated hardware.",
    },
    {
        "name": "Patch Cable",
        "category": "Cabling",
        "description": "Connects network equipment to ports or patch panels.",
    },
    {
        "name": "Rackmount Server",
        "category": "Compute",
        "description": "Provides compute capacity in an equipment rack.",
    },
]


@app.get("/")
def index():
    return render_template("index.html", items=ITEMS, query="")


@app.get("/search")
def search():
    query = request.args.get("q", "").strip()
    needle = query.casefold()
    items = [item for item in ITEMS if needle in item["name"].casefold()]
    return render_template("index.html", items=items, query=query)


if __name__ == "__main__":
    app.run()

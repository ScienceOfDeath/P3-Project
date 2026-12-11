# Inventory Search

A small Flask site that lists inventory items and lets you search them.

## Features

- **Front page** (`/`): shows every item as a card.
- **Search** (`/search?q=...`): case-insensitive search across item name, category and
  description. Multiple words must all match (e.g. `network cable`). An empty query lists
  all items.
- **Item detail** (`/items/<id>`): full information for a single item.
- Custom 404/500 error pages, responsive layout, accessible search form.

## Setup

Requires Python 3.9+.

```sh
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
```

## Run

```sh
python app.py
```

Then open http://127.0.0.1:5000.

Environment variables:

| Variable      | Default | Purpose                                   |
|---------------|---------|-------------------------------------------|
| `PORT`        | `5000`  | Port to listen on                         |
| `FLASK_DEBUG` | unset   | Set to `1` for debug mode (local dev only) |

For production, run under a WSGI server instead of the built-in dev server, e.g.
`pip install waitress && waitress-serve --port=8000 app:app`.

## Tests

```sh
pip install -r requirements-dev.txt
pytest
```

## Project layout

```
app.py                 Flask app: routes, item data, search logic
templates/base.html    Shared layout (header + search bar)
templates/index.html   Front page
templates/search.html  Search results
templates/item.html    Item detail page
templates/error.html   404/500 page
templates/_item_list.html  Item card grid (shared partial)
static/style.css       Styles
tests/test_app.py      Test suite
```

## Adding items

Items live in the `ITEMS` list in `app.py`. Each item needs a unique integer `id`,
plus `name`, `category` and `description`.

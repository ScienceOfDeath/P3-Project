# Inventory Search

A small Flask site that lists inventory items and lets you search them.

## Features

- **Front page** (`/`): all items shown as cards with category, description, price and stock status.
- **Search** (`/search?q=...`): case-insensitive search across name, category and description.
  Each word in the query must match (e.g. `fiber cable`). The search box is in the header on every page.
- **Item pages** (`/item/<id>`): details for a single item.
- Custom 404 page, security headers (CSP, nosniff, frame denial), and debug mode off by default.

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python app.py                 # http://127.0.0.1:5000
FLASK_DEBUG=1 python app.py   # with debug/auto-reload (development only)
```

For production, use a WSGI server such as `waitress` (Windows) or `gunicorn` (Linux):

```bash
pip install waitress
waitress-serve --port=8000 app:app
```

## Tests

```bash
python -m pytest
```

## Project layout

```
app.py              routes, item data and search logic
templates/
  base.html         shared layout (header with search box, footer)
  index.html        front page
  search.html       search results
  item.html         item detail page
  404.html          not-found page
  _item_card.html   item card partial used by index and search
static/style.css    styles
test_app.py         test suite
```

## Editing items

Items are stored in the `ITEMS` list in `app.py`. Each item needs a unique `id`, plus
`name`, `category`, `description`, `price` and `stock`.

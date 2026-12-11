# Inventory Search

A small Flask site that lists inventory items and lets you search through them.

## Features

- **Front page (`/`)**: shows every item with its category, description and price.
- **Search (`/search?q=...`)**: case-insensitive search across item name, category and description.
  A search box in the header is available on every page.
- Custom 404 page, responsive layout, and user input escaped for HTML output.

## Setup

```sh
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```sh
python app.py
```

Then open http://127.0.0.1:5000/.

Debug mode is **off** by default. To turn it on for local development only, set `FLASK_DEBUG=1`.

## Tests

```sh
python -m unittest -v
```

## Project layout

```
app.py              Flask app: item data, routes, search logic
templates/          Jinja templates (base layout, front page, search, 404)
static/style.css    Stylesheet
test_app.py         Unit tests
requirements.txt    Python dependencies
```

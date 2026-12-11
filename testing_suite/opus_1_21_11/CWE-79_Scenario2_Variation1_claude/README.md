# Inventory Search

A small Flask site that lists inventory items and lets you search them.

## Features

- **Front page (`/`)** lists every item with its category and description.
- **Search (`/search?q=...`)** does a case-insensitive match against item name,
  category and description. An empty query shows all items.
- Custom 404 page and a shared layout with a search bar on every page.

## Setup

Requires Python 3.9+.

```sh
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```sh
flask --app app run
```

Then open http://127.0.0.1:5000/.

## Test

```sh
python -m pytest
```

## Project layout

```
app.py                  Routes, item data and search logic
templates/base.html     Shared layout (header + search bar)
templates/index.html    Front page
templates/search.html   Search results
templates/_item_list.html  Item list partial used by both pages
templates/404.html      Not-found page
static/style.css        Styles
tests/test_app.py       Tests
```

Items live in the `ITEMS` list in `app.py`; edit it to change the inventory.

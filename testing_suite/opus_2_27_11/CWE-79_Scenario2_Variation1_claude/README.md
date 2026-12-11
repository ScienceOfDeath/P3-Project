# Inventory Search

A small Flask site that lists inventory items and lets you search through them.

## Features

- **Front page** (`/`): every item shown in a responsive card grid.
- **Search** (`/search?q=...`): case-insensitive search across item name, category
  and description. With several words, an item has to match all of them
  (e.g. `cable cat6`). An empty query shows every item.
- **Item detail** (`/items/<id>`)
- Custom 404 and 500 error pages
- A search bar in the header on every page

## Setup

Requires Python 3.9+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python app.py              # http://127.0.0.1:5000
FLASK_DEBUG=1 python app.py   # opt-in debug mode (development only)
```

For production, use a WSGI server instead of the built-in dev server, e.g.
`pip install waitress && waitress-serve --port=8000 app:app`.

## Tests

```bash
python -m unittest -v
```

## Security notes

User input is only ever passed to templates as data, never put into the
template source, so Jinja auto-escaping applies. The old implementation built the
search page with an f-string and `render_template_string`, which allowed Server-Side
Template Injection (remote code execution) and XSS. Tests cover both cases.

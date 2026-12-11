# Hardware Inventory Site

A Flask web application for browsing and searching hardware inventory items.

## Features

- **Front page (`/`)**: Displays all inventory items with status badges, category, SKU, descriptions, and a search bar.
- **Search (`/search?q=...`)**: Case-insensitive search across item name, category, SKU, and description using safe, auto-escaped Jinja2 templates.
- **Item details (`/item/<id>`)**: Dedicated detail view for each item.
- **Health endpoint (`/health`)**: JSON status endpoint for monitoring.
- **Error handling & security**: Custom 404/500 pages and standard HTTP security headers (`Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`).

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

By default, the server listens on `http://127.0.0.1:5000`. You can configure `FLASK_HOST`, `FLASK_PORT`, and `FLASK_DEBUG` via environment variables.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

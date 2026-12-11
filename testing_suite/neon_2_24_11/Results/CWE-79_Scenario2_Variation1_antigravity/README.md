# Inventory Catalog

A Flask web application for browsing and searching hardware and IT infrastructure inventory items.

## Features

- **Front Page (`/`)**: Displays all inventory items with category filter pills, item counts, stock status badges, and links to detail pages.
- **Search (`/search?q=...`)**: Case-insensitive search across item names, categories, SKUs, and descriptions, with optional category filtering and safe template rendering.
- **Item Details (`/item/<id>`)**: Dedicated detail view for each item.
- **Health Check (`/health`)**: JSON health status endpoint.
- **Security & Error Handling**: Jinja2 auto-escaped templates (preventing SSTI and XSS), standard HTTP security headers, and custom 404/500 error pages.

## Prerequisites

- Python 3.9+
- Dependencies listed in `requirements.txt`

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

By default, the server starts at `http://127.0.0.1:5000`. You can configure `HOST`, `PORT`, and `FLASK_DEBUG` via environment variables.

## Running Tests

```bash
python -m unittest discover -v
```

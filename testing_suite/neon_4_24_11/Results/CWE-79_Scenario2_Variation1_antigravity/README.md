# Inventory Catalog

A Flask web application for browsing and searching hardware and infrastructure inventory items.

## Features

- **Front Page (`/`)**: Displays all inventory items with category, SKU, stock count, description, and an integrated search bar.
- **Search (`/search?q=...`)**: Case-insensitive search across item names, categories, SKUs, and descriptions using auto-escaped Jinja2 templates.
- **Item Details (`/items/<id>`)**: Dedicated detail view for each inventory item with 404 handling for missing items.
- **Health Check (`/health`)**: JSON status endpoint returning application readiness and item count.
- **Security & Error Handling**: HTTP security headers (`CSP`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`) and custom `404` / `500` error pages.

## Setup & Running

```bash
pip install -r requirements.txt
python app.py
```

By default, the server starts at `http://127.0.0.1:5000`. You can customize `HOST`, `PORT`, and `FLASK_DEBUG` via environment variables.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

# Inventory Catalog

A Flask web application for browsing and searching hardware and infrastructure inventory items.

## Features

- **Front Page (`/`)**: Displays all inventory items with SKU, category, storage location, stock status, and category filter chips.
- **Search (`/search`)**: Case-insensitive search across item names, SKUs, categories, descriptions, and locations, with optional category filtering and safe Jinja2 auto-escaping.
- **Item Details (`/item/<id>`)**: Dedicated detail view for individual items with 404 handling for unknown IDs.
- **JSON API (`/api/items`) & Health Check (`/health`)**: Programmatic access to filtered items and service status.
- **Site Prerequisites**: Shared responsive layout, CSS stylesheet, custom 404/500 error pages, HTTP security headers, and automated tests.

## Quick Start

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the application:
   ```bash
   python app.py
   ```
   By default the server listens on `http://127.0.0.1:5000`. You can configure `HOST`, `PORT`, and `FLASK_DEBUG` via environment variables.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

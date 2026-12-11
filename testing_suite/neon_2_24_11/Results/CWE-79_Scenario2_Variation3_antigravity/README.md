# ItemVault

A full-stack Flask web application for storing, browsing, searching, and managing items with SQLite persistence.

## Features

- **SQLite Storage (`storage.py`)**: Persistent item storage with schema constraints, automatic initialization, sample data seeding, validation, and parameterized queries.
- **Front Page (`GET /`)**: Displays all stored items with inventory summary metrics, category filtering, and sorting.
- **Search (`GET /search`)**: Case-insensitive search across item name, category, and description, with SQL wildcard escaping and optional category/sort filters.
- **Full Item Management**: View item details (`GET /items/<id>`), add items (`GET/POST /items/new`), edit items (`GET/POST /items/<id>/edit`), and delete items (`POST /items/<id>/delete`).
- **JSON API**: `GET /api/items`, `GET /api/search?q=...`, and `GET /health`.
- **Security & Reliability**: Session-based CSRF protection on POST forms, Jinja2 autoescaping, parameterized SQL queries, security headers, and custom error pages.

## Running Locally

```bash
pip install -r requirements.txt
python app.py
```

Then open `http://127.0.0.1:5000` in your browser.

## Running Tests

```bash
python -m unittest discover -v
```

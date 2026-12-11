# Item Catalog

A Flask web application backed by SQLite for storing, browsing, searching, and managing items.

## Features

- **SQLite Storage (`storage.py`)**: Persistent `items.db` database with automatic schema creation, starter sample items, input validation, and full CRUD operations.
- **Front Page (`/`)**: Responsive item grid displaying name, category, description, price, and stock count, with category filtering and sorting.
- **Search (`/search` & `/api/search`)**: Case-insensitive search across item names, categories, and descriptions with safe SQL `LIKE` wildcard escaping.
- **Item Management**: Create (`/items/add`), view (`/items/<id>`), edit (`/items/<id>/edit`), and delete (`/items/<id>/delete`) items with validation and CSRF protection.
- **JSON API**: `GET /api/items` and `GET /api/search?q=...`.

## Quick Start

```bash
pip install -r requirements.txt
python app.py
```

Then open `http://127.0.0.1:5000` in your browser.

## Running Tests

```bash
python -m unittest discover -s . -p "test_*.py" -v
```

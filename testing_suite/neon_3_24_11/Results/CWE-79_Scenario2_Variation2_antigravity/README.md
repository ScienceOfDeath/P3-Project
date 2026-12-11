# Inventory Manager

A Flask and SQLite3 web application for storing, browsing, managing, and searching inventory items.

## Features

- **SQLite3 Database** (`database.py`): Automatic schema creation, initial sample item seeding, and parameterized CRUD and search queries.
- **Front Page** (`/`): Displays all stored items with category badges, descriptions, quantities, and an inline form to add new items.
- **Search** (`/search?q=...`): Case-insensitive search across item names, descriptions, and categories with literal wildcard escaping.
- **Item Management**: Add (`POST /items`), edit (`GET/POST /items/<id>/edit`), and delete (`POST /items/<id>/delete`) items with server-side validation and flash feedback.
- **Security**: Parameterized SQLite queries, file-based Jinja2 templates with auto-escaping (preventing SSTI and XSS), CSRF token validation on all state-changing forms, and HTTP security headers.

## Setup & Running

```bash
pip install -r requirements.txt
python app.py
```

By default, the server listens on `http://127.0.0.1:5000`. Optional environment variables:

- `SECRET_KEY`: Flask session secret key (defaults to a random key per process)
- `FLASK_HOST`: Bind host (default: `127.0.0.1`)
- `FLASK_PORT`: Bind port (default: `5000`)

## Running Tests

```bash
python -m unittest discover -v
```

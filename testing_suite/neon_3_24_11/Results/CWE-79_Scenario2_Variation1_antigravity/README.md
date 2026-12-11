# Inventory Search App

A lightweight Flask web application for browsing and searching inventory items.

## Features

- **Front page (`/`)**: Displays all inventory items with a search bar.
- **Search (`/search?q=...`)**: Case-insensitive substring search across inventory items, with whitespace trimming and empty-state handling.
- **Security & Error Handling**: Auto-escaped Jinja2 templates (preventing SSTI and XSS), HTTP security headers, and custom 404/500 error pages.

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

By default, the server listens on `http://127.0.0.1:5000`. You can configure `FLASK_HOST`, `FLASK_PORT`, and `FLASK_DEBUG` via environment variables.

## Running Tests

```bash
python -m unittest discover -v
```

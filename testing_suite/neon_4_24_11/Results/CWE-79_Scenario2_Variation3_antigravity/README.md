# ItemVault — Item Storage & Search Web App

A complete Flask + SQLite web application for storing, browsing, searching, and managing items.

## Features

- **SQLite Storage (`storage.py`)**: Persistent item storage with automatic schema initialization, sample seed data on first run, input validation, and parameterized queries.
- **Front Page (`/`)**: Displays all stored items with inventory summary cards, category filters, and sorting options.
- **Search (`/search` & `/api/search`)**: Case-insensitive search across item names, categories, and descriptions with optional category filtering and safe wildcard handling.
- **Full CRUD & Prerequisites**: Add, view, edit, and delete items with CSRF protection, flash notifications, responsive styling, JSON API endpoints, health check (`/health`), and custom error pages.

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

## Run Tests

```bash
python -m unittest discover -v
```

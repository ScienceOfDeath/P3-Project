# Inventory Manager

A lightweight Flask + SQLite web application for storing, viewing, managing, and searching inventory items.

## Features

- **SQLite Database (`database.py`)**: Stores items (`name`, `category`, `quantity`, `description`, `created_at`) with automatic schema initialization and starter seed data.
- **Front Page (`GET /`)**: Displays all stored items, an inline form to add new items, and a search bar.
- **Search (`GET /search?q=...`)**: Case-insensitive, parameterized SQL search across item names, categories, and descriptions, with safe HTML/template escaping.
- **Item Management**: Create (`POST /items`), edit (`GET/POST /items/<id>/edit`), and delete (`POST /items/<id>/delete`) items with input validation and flash feedback.
- **Error Handling & Styling**: Custom 404/500 pages and responsive CSS (`static/style.css`).

## Setup & Running

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run the application:
   ```bash
   python app.py
   ```
   Open `http://127.0.0.1:5000` in your browser. The SQLite database (`inventory.db`) is created automatically on first run.

### Optional Environment Variables

- `SECRET_KEY`: Secret key used by Flask sessions/flash messages (set a strong random value in production).
- `FLASK_DEBUG`: Set to `1` to enable debug mode during local development.

## Running Tests

```bash
python -m unittest discover -v
```

# Inventory Search

A small Flask + SQLite web app for storing, browsing and searching inventory items.

## Features
- **SQLite database** (`items.db`, created automatically and seeded with sample items on first run)
- **Front page** (`/`) listing all items
- **Search** (`/search?q=...`): case-insensitive match on name, description and category
- **Add items** (`/items/new`) with form validation, plus **delete** from any list
- CSRF-protected forms, autoescaped output, parameterized SQL, custom 404/400 pages

## Setup
```bash
pip install -r requirements.txt
python app.py            # on Windows: py app.py
```
Then open http://127.0.0.1:5000

## Configuration (environment variables)
| Variable       | Default            | Purpose                                     |
|----------------|--------------------|---------------------------------------------|
| `INVENTORY_DB` | `./items.db`       | Path to the SQLite database file            |
| `SECRET_KEY`   | random per start   | Session signing key; set it so sessions survive restarts |
| `FLASK_DEBUG`  | unset              | Set to `1` to enable debug mode (dev only)  |

## Tests
```bash
python -m unittest -v test_app
```
Tests use a temporary database and never touch `items.db`.

## Production
`app.run()` is Flask's development server. For deployment, use a WSGI server, e.g.
`pip install waitress` then `waitress-serve app:app`, and set a fixed `SECRET_KEY`.

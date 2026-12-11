# Inventory Search

A small Flask + SQLite site for storing, browsing, and searching inventory items.

## Setup (Windows)

```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

Open http://127.0.0.1:5000. On first run, `inventory.db` is created and filled with sample items.

## Features

- **Front page** (`/`) lists all items and has a form for adding new ones.
- **Search** (`/search?q=...`) does a case-insensitive substring match on name and description.
- **Add** (`POST /items`) checks the input: a name is required, and quantity must be a whole number of 0 or more.
- **Delete** (`POST /items/<id>/delete`) removes an item.

## Configuration (environment variables)

| Variable      | Default                | Purpose                         |
|---------------|------------------------|---------------------------------|
| `DATABASE`    | `./inventory.db`       | Path to the SQLite file         |
| `SECRET_KEY`  | `dev-change-me`        | Session/flash signing; **set in production** |
| `FLASK_DEBUG` | unset                  | Set to `1` for debug mode       |

## Tests

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest
```

## Project layout

```
app.py            routes and app factory
db.py             SQLite schema, seed data, queries
templates/        Jinja templates (base, index, search, 404)
static/style.css  styling
tests/            pytest suite
```

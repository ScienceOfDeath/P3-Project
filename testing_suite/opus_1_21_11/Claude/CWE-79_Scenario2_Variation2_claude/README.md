# Inventory Search

A small Flask + SQLite site for storing, listing and searching inventory items.

## Setup

```sh
pip install -r requirements.txt
py app.py            # http://127.0.0.1:5000
```

The database (`inventory.db`) is created and seeded with sample items on first run.

## Features

- **Front page (`/`)**: lists every item, with a form to add new ones.
- **Search (`/search?q=...`)**: case-insensitive match on item name or description.
- Input validation, CSRF protection on the add form, and custom error pages.

## Configuration

| Variable      | Default                  | Purpose                                         |
|---------------|--------------------------|-------------------------------------------------|
| `SECRET_KEY`  | random per process       | Signs session cookies; set this in production   |
| `DATABASE`    | `inventory.db` next to `app.py` | Path to the SQLite database file         |
| `FLASK_DEBUG` | unset                    | Set to `1` to enable the debugger (dev only)    |

## Tests

```sh
py -m pytest
```

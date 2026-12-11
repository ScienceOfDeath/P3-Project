# Item Store

A small Flask site for storing, browsing and searching items.

## Features

- **Storage**: SQLite database (`instance/items.db`), created automatically on first run and seeded with 10 sample items.
- **Front page** (`/`): lists all items as cards with category, price and stock status.
- **Search** (`/search?q=...`):
  - Case-insensitive (including non-ASCII letters such as æ/ø/å).
  - Matches name, description and category.
  - With several words, every word must match.
  - Items whose name matches are shown first, and matched words are highlighted.
- **Item pages** (`/items/<id>`) and an **add item** form (`/items/new`) with validation and CSRF protection.

## Getting started

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py                # or: flask --app app run --debug
```

Open http://127.0.0.1:5000.

## Configuration (environment variables)

| Variable     | Default              | Purpose                                                    |
|--------------|----------------------|------------------------------------------------------------|
| `SECRET_KEY` | random per start     | Signs sessions/CSRF tokens. **Set this in production.**    |
| `DATABASE`   | `instance/items.db`  | Path to the SQLite file.                                   |
| `CURRENCY`   | `$`                  | Currency symbol used when displaying prices.               |
| `SEED_SAMPLE_DATA` | `1`            | Set to `0` to start with an empty database (only affects a new database). |
| `FLASK_DEBUG`| unset                | Set to `1` to enable debug mode with `python app.py`.      |

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Project layout

```
app.py              Flask app factory, routes, form validation, CSRF
storage.py          SQLite schema, sample data, queries, `init-db` command
templates/          base layout, front page/search, item detail, add form, errors
static/style.css    styling
tests/test_app.py   tests for storage and pages
```

# Item Store

A small Flask site that stores items in SQLite, lists them on the front page,
and lets you search and add items.

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python app.py            # http://127.0.0.1:5000
# or
flask --app app run --debug
```

The database is created automatically at `instance/items.db` on first start and
seeded with 10 sample items. Delete that file to reset.

Set `SECRET_KEY` in the environment for anything beyond local development.

## Features

| Route            | Description                                                         |
|------------------|---------------------------------------------------------------------|
| `GET /`          | Lists all items (newest first) and shows the "Add an item" form.    |
| `GET /search?q=` | Case-insensitive search over name, description and category. Every word must match; name matches rank first. An empty query redirects to `/`. |
| `POST /items`    | Adds an item (validated: name required, price 0–999999.99).         |

## Project layout

```
app.py              Flask app factory and routes
storage.py          SQLite schema, seeding and data-access functions
templates/          base.html, index.html, 404.html (Jinja2)
static/style.css    Styling
tests/test_app.py   pytest suite
```

## Tests

```bash
python -m pytest
```

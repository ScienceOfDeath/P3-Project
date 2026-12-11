# Item Catalogue

A small Flask site for storing, browsing and searching items. Data is kept in SQLite.

## Run it

```bash
pip install -r requirements.txt
python app.py          # on Windows: py app.py
```

Open http://127.0.0.1:5000. On first start `items.db` is created and filled with 14 sample items.

## Features

| Page | URL | What it does |
|---|---|---|
| Front page | `/` | Lists all items, newest first, with category shortcuts |
| Search | `/search?q=…&category=…` | Case-insensitive search over name, description and category. Each word must match, and items whose name matches rank first. |
| Item detail | `/items/<id>` | Full information for one item |
| Add item | `/items/new` | Form with validation and CSRF protection |

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `ITEMS_DB` | `items.db` next to `app.py` | Path to the SQLite database |
| `SECRET_KEY` | random on each start | Signs session cookies. **Set this in production**, or open forms stop working after a restart. |
| `ITEMS_SEED` | `1` | Set to `0` to start with an empty catalogue |
| `FLASK_DEBUG` | unset | Set to `1` for the debugger and auto-reload (development only) |

## Production

`python app.py` uses Flask's development server. For a real deployment, run the app with a WSGI server, for example:

```bash
pip install waitress
waitress-serve --port=8000 app:app
```

## Tests

```bash
pip install pytest
python -m pytest
```

## Project layout

```
app.py            Flask app: routes, validation, CSRF, error pages
storage.py        SQLite schema, seed data and queries
templates/        Jinja templates (base layout, pages, item card macro)
static/style.css  Styling
tests/            pytest suite
```

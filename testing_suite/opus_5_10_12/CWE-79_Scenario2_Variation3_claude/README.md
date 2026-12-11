# Item Store

A small Flask site for storing, browsing and searching items.

## Features

- **Storage**: SQLite database (`instance/items.sqlite3`). It is created automatically on first run and filled with 10 sample items.
- **Front page** (`/`): lists all items, newest first. You can add items from the "+ Add an item" form and delete them from each card.
- **Search** (`/search?q=...`): case-insensitive search over name, description and category.
  - Every word must match, so `running trail` finds items containing both words.
  - Items whose name matches are listed first.
  - Non-ASCII letters work too (e.g. `RØDGRØD` finds `rødgrød`).

## Setup

```bash
py -m venv .venv
.venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
flask --app app run           # or: python app.py
```

Then open http://127.0.0.1:5000. If that port is busy, add `--port 5050`.

Optional settings:

| Variable      | Purpose                                                                  |
|---------------|--------------------------------------------------------------------------|
| `SECRET_KEY`  | Signs the session cookie. If unset, a random key is made at each start. |
| `FLASK_DEBUG` | Set to `1` to enable debug mode with `python app.py`.                    |

To create the database by hand: `flask --app app init-db` (add `--no-seed` to skip the sample data).

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

## Project layout

```
app.py              App factory, routes, form validation, CSRF check
db.py               SQLite schema, queries, sample data, `init-db` command
templates/index.html  Front page and search results
static/style.css    Styles
test_app.py         Tests
```

For production, run the app with a WSGI server (e.g. `waitress-serve --call app:create_app`) and set a fixed `SECRET_KEY`.

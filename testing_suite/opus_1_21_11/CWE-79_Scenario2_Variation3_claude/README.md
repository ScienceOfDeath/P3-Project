# Item Store

A small Flask site for storing, browsing, and searching items.

## Features

- **Storage**: items are stored in SQLite (`items.db`, created on first run and seeded with sample items).
- **Front page** (`/`): all items, newest first.
- **Search** (`/search?q=...`): matches the name, description, and category. Case-insensitive (including æ/ø/å). Every word must match. Name matches are listed first.
- **Add items** (`/items/new`): form with validation. Each item has its own page at `/items/<id>`.

## Run

```sh
pip install -r requirements.txt
py app.py                       # http://127.0.0.1:5000
```

Or with the Flask CLI: `flask --app app run --debug`.
`flask --app app init-db` creates the database and loads sample data manually.

## Configuration

| Variable          | Default            | Purpose                                 |
|-------------------|--------------------|-----------------------------------------|
| `ITEMS_DATABASE`  | `./items.db`       | Path of the SQLite database file        |
| `SECRET_KEY`      | dev placeholder    | Signs session cookies. **Set it in production.** |
| `FLASK_DEBUG`     | unset              | `1` enables debug mode with `py app.py` |

For production, use a WSGI server instead of `app.run()`, for example `pip install waitress` and then `waitress-serve app:app`.

## Tests

```sh
py -m unittest -v test_app
```

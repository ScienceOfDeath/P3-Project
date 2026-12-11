# Inventory Search

A small Flask + SQLite site for storing, listing and searching inventory items.

## Features
- **Database**: SQLite (`inventory.db`, schema in `schema.sql`). Created automatically on
  first start and filled with sample items.
- **Front page** (`/`): lists all items, sorted by name.
- **Search** (`/search?q=...`): case-insensitive (including æ/ø/å), matches name,
  description and category. Every word must match, and name matches are listed first.
- **Add item** (`/items/new`): form with validation and CSRF protection.
- Error pages, security headers and parameterized SQL. All output is auto-escaped.

## Setup
```
py -m pip install -r requirements.txt
py app.py                      # http://127.0.0.1:5000
```
Options (environment variables):

| Variable      | Default                  | Purpose                                         |
|---------------|--------------------------|-------------------------------------------------|
| `PORT`        | `5000`                   | Port for `py app.py`                            |
| `HOST`        | `127.0.0.1`              | Interface to bind                               |
| `DATABASE`    | `./inventory.db`         | SQLite file path                                |
| `SECRET_KEY`  | random per start         | Session/CSRF signing key; **set this in production** |
| `FLASK_DEBUG` | off                      | `1` enables the debugger (never in production)  |

## Database commands
```
py -m flask --app app init-db                  # create tables (safe to re-run)
py -m flask --app app init-db --seed           # + sample items if the table is empty
py -m flask --app app init-db --reset --seed   # wipe all items, then re-seed
```

## Tests
```
py -m unittest discover -s tests -v
```

## Production
The built-in server is for development only. Use a WSGI server, e.g.
`waitress-serve --port=8000 app:app` (Windows) or `gunicorn app:app`, and set `SECRET_KEY`.

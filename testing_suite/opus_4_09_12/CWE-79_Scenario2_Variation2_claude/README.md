# Inventory Search

A small Flask + SQLite site for storing, browsing and searching inventory items.

## Features

- **SQLite database:** an `items` table (name, description, category, quantity, created_at), created automatically on startup and seeded with sample items when empty.
- **Front page (`/`):** lists all items and has a form to add new ones.
- **Search (`/search?q=...`):** case-insensitive substring search over name, description and category. Name matches are listed first.
- **Item details (`/items/<id>`)** and **deletion** (`POST /items/<id>/delete`).
- **Security:** parameterized SQL, `%`/`_` matched literally in searches, auto-escaped templates, CSRF tokens on all POST forms, and input length/range validation.
- Custom 400/404/405/500 error pages.

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
flask --app app run          # http://127.0.0.1:5000
# or: python app.py
```

The database file is created at `instance/inventory.sqlite3`. To create it explicitly or without sample data:

```bash
flask --app app init-db            # with sample items (only if empty)
flask --app app init-db --no-seed  # tables only
```

To start fresh, delete `instance/inventory.sqlite3`.

### Configuration

| Env var       | Purpose |
|---------------|---------|
| `SECRET_KEY`  | Signs session cookies (used for CSRF tokens). If unset, a random key is generated on each start, which invalidates open forms after a restart. **Set this in production.** |
| `FLASK_DEBUG` | `1` enables debug mode when running `python app.py`. |

For production, run behind a WSGI server (e.g. `waitress-serve --call app:create_app` on Windows or `gunicorn "app:create_app()"` on Linux).

## Tests

```bash
python -m pytest
```

## Notes

SQLite's `LIKE` ignores case only for ASCII letters, so `æ`/`Æ` and similar non-ASCII characters are matched case-sensitively.

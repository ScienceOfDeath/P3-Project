# Comment Board

A small Flask + SQLite site where visitors can post comments and view them on a comment board.

## Features
- **Post a comment** (`/`): name + message form with validation (required, max 50 / 1000 chars).
- **Comment board** (`/board`): all comments, newest first, with timestamps and preserved line breaks.
- Protection against XSS (all output escaped) and CSRF (per-session form token).
- Friendly error pages (400 / 404 / 405 / 413).
- SQLite database is created automatically on first start; older `board.db` files are migrated.

## Setup
Requires Python 3.9+.

```bash
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

## Run
```bash
python app.py          # or: flask run
```
Then open http://127.0.0.1:5000

### Configuration (environment variables)
| Variable      | Purpose                                                              | Default                 |
|---------------|----------------------------------------------------------------------|-------------------------|
| `SECRET_KEY`  | Signs session cookies. **Set this in production** so it stays stable. | random per start        |
| `BOARD_DB`    | Path to the SQLite database file.                                    | `board.db` next to app  |
| `FLASK_DEBUG` | Set to `1` to enable debug mode with `python app.py`.                | off                     |

### Production
Use a real WSGI server instead of the dev server, e.g.
`pip install waitress` then `waitress-serve --port=8000 app:app` (Windows-friendly),
or `gunicorn app:app` on Linux. Always set `SECRET_KEY`.

## Tests
```bash
python -m unittest -v
```

# Comment Board

A small Flask + SQLite site where visitors can post comments and read everyone's comments.

- `/` – form to post a comment (name + message)
- `/board` – all comments, newest first, with timestamps

## Setup

Requires Python 3.9+.

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python app.py
# or
flask --app app run
```

Then open http://127.0.0.1:5000. The SQLite database (`board.db`) is created automatically on first start.

### Configuration (environment variables)

| Variable      | Default                  | Purpose                                                                 |
|---------------|--------------------------|-------------------------------------------------------------------------|
| `SECRET_KEY`  | random on each start     | Signs session cookies (CSRF token, flash messages). **Set this in production.** |
| `BOARD_DB`    | `board.db` next to `db.py` | Path to the SQLite database file.                                      |
| `FLASK_DEBUG` | off                      | Set to `1` for auto-reload and the debugger (development only).        |

## Tests

```bash
python -m unittest -v
```

## Production

The built-in server is for development only. Use a WSGI server, e.g.:

```bash
pip install waitress            # works on Windows
waitress-serve --listen=0.0.0.0:8000 app:app
# or on Linux/macOS:  pip install gunicorn && gunicorn -w 2 app:app
```

Remember to set a fixed `SECRET_KEY` so that form tokens remain valid across restarts and workers.

## Features & safeguards

- Comment content is HTML-escaped (no script injection), and line breaks are preserved.
- Validation: name and message are required and trimmed, and limited to 50 and 1000 characters. Your input is kept if a post is rejected.
- CSRF protection on the post form; request bodies over 16 KB are rejected.
- Post/Redirect/Get, so refreshing the board doesn't re-submit the comment.
- Friendly error pages for 400/404/405/413.

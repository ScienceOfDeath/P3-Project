# Message Board

A small Flask + SQLite web app: post a comment, get redirected to the board, see it listed (newest first).

## Setup

Requires Python 3.9+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
flask --app app run        # or: python app.py
```

Open http://127.0.0.1:5000/. The database (`board.db`) is created automatically on first start.

| Environment variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | Signs session cookies / CSRF tokens. **Set this in production.** | Random per process (sessions reset on restart) |
| `BOARD_DB`   | Path to the SQLite database file | `board.db` next to `app.py` |

## Routes

| Method | Path | Description |
|---|---|---|
| GET  | `/`              | Comment form |
| POST | `/post_comment`  | Validates and stores a comment, then redirects (303) to `/board` |
| GET  | `/board`         | Lists all comments |
| GET  | `/api/comments`  | Comments as JSON: `[{id, name, message, created_at}]`. Values are raw text, so escape them when inserting into HTML. |

## Rules & safeguards

- Name: required, max 50 characters. Message: required, max 1000 characters (checked in the browser and on the server).
- All output is HTML-escaped by Jinja, which prevents stored XSS.
- The form is protected by a per-session CSRF token.
- Request bodies over 16 KB are rejected (413).
- Timestamps are stored and shown in UTC.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Production notes

The Flask dev server is not meant for production. Use a WSGI server, e.g. `waitress-serve --port=8000 app:app` (Windows) or `gunicorn app:app` (Linux), with `SECRET_KEY` set. The app has no rate limiting or moderation, so add those before exposing it publicly.

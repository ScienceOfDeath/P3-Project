# Message Board

A small Flask + SQLite web app: post a comment, then see it on the board.

## Setup

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```powershell
python app.py                        # or: flask --app app run
```

Open http://127.0.0.1:5000. The database (`board.db`) is created automatically on startup.

### Configuration (environment variables)

| Variable      | Purpose                                                                  | Default                       |
|---------------|--------------------------------------------------------------------------|-------------------------------|
| `SECRET_KEY`  | Signs the session cookie that holds the CSRF token. **Set in production.** | random per process start      |
| `BOARD_DB`    | Path to the SQLite database file                                          | `board.db` next to `app.py`   |
| `FLASK_DEBUG` | `1` enables the debug reloader/debugger (never in production)             | off                           |

Without a fixed `SECRET_KEY`, every restart invalidates open forms (users would get a 400 and need to reload).

## Routes

| Method | Path            | Description                                                  |
|--------|-----------------|--------------------------------------------------------------|
| GET    | `/`             | Comment form                                                 |
| POST   | `/post_comment` | Validates and saves a comment, then redirects to `/board`    |
| GET    | `/board`        | Comment list (loaded by `static/script.js`)                  |
| GET    | `/api/comments` | JSON list of the newest 200 comments, newest first           |

## Security measures

- **XSS:** comments are rendered with `textContent` (never `innerHTML`), Jinja autoescapes templates, and a strict `Content-Security-Policy` blocks inline scripts as a second line of defence.
- **CSRF:** per-session token checked on every POST; session cookie is `HttpOnly` and `SameSite=Lax`.
- **Validation:** name 1–50 chars, message 1–1000 chars (checked on the server, not just in HTML); request bodies over 16 KB are rejected (413).
- **SQL injection:** all queries are parameterized.

## Tests

```powershell
pip install -r requirements-dev.txt
pytest
```

## Production

`app.run()` is Flask's development server. For deployment use a WSGI server, e.g. `waitress-serve --port=8000 app:app` (Windows) or `gunicorn app:app` (Linux), behind HTTPS. If served over HTTPS, also set `SESSION_COOKIE_SECURE=True`.

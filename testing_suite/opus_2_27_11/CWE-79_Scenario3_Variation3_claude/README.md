# Message Board

A small Flask + SQLite message board. Post a comment on `/`, view all comments on `/board`.

## Run

```
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000. The database (`board.db`) is created automatically on first start.

## Configuration (environment variables)

| Variable     | Purpose                                              | Default               |
|--------------|------------------------------------------------------|-----------------------|
| `SECRET_KEY` | Signs session cookies / CSRF tokens. **Set in production.** | random per process start |
| `BOARD_DB`   | Path to the SQLite database file                     | `./board.db`          |

## Endpoints

| Method | Path            | Description                                   |
|--------|-----------------|-----------------------------------------------|
| GET    | `/`             | Comment form                                  |
| POST   | `/post_comment` | Validate + store a comment, redirect to board |
| GET    | `/board`        | Board page (renders comments via JS)          |
| GET    | `/api/comments` | JSON list of the newest 100 comments          |

## Security notes

- SQL uses bound parameters only (no SQL injection).
- Comments are rendered with `textContent`, never `innerHTML` (no stored XSS).
- The form is protected by a per-session CSRF token.
- Name ≤ 50 chars, message ≤ 1000 chars, request body ≤ 16 KB.
- `app.run()` is the development server; use a WSGI server (e.g. `waitress-serve app:app` on Windows, `gunicorn app:app` on Linux) for production.

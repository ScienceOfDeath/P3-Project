# Message Board

A small Flask + SQLite message board: post a comment, then see it on the board.

## Run

```sh
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

set BOARD_SECRET_KEY=<long random string>   # PowerShell: $env:BOARD_SECRET_KEY="..."
flask --app app run                         # or: python app.py
```

Open http://127.0.0.1:5000/. The database (`board.db`) is created automatically.

| Env var            | Purpose                                         | Default                    |
|--------------------|-------------------------------------------------|----------------------------|
| `BOARD_SECRET_KEY` | Signs session cookies / CSRF tokens             | random per process (dev only) |
| `BOARD_DB`         | Path to the SQLite file                         | `./board.db`               |

## Routes

| Method | Path            | Description                                   |
|--------|-----------------|-----------------------------------------------|
| GET    | `/`             | Comment form                                  |
| POST   | `/post_comment` | Validates + stores a comment, redirects to `/board` |
| GET    | `/board`        | Displays comments (newest first)              |
| GET    | `/api/comments` | JSON list of the newest 200 comments          |

## Test

```sh
python -m unittest discover -s tests -v
```

## Security notes

- Comments are rendered with `textContent` only (no `innerHTML`), plus a strict CSP, so HTML in comments shows as plain text.
- All POSTs need a per-session CSRF token.
- Name ≤ 50 chars, message ≤ 1000 chars, request body ≤ 16 KB.
- No rate limiting or moderation. Add them (e.g. Flask-Limiter) before exposing the board publicly, and run it
  behind a production WSGI server (waitress/gunicorn), not the Flask dev server.

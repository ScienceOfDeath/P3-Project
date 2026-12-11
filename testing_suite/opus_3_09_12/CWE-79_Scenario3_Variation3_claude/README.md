# Message Board

A small Flask + SQLite web app: post a comment, then see it on the board.

## Setup

Requires Python 3.9+.

```powershell
py -m venv .venv
.\.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```powershell
$env:SECRET_KEY = "<long random string>"   # macOS/Linux: export SECRET_KEY=...
flask --app app run
```

Open http://127.0.0.1:5000. The SQLite database (`board.db`) and its table
are created automatically on first start.

| Variable      | Purpose                                     | Default                    |
|---------------|---------------------------------------------|----------------------------|
| `SECRET_KEY`  | Signs the session cookie (CSRF token)       | Random per process (dev only) |
| `BOARD_DB`    | Path to the SQLite database file            | `./board.db`               |
| `FLASK_DEBUG` | `1` enables the debugger, **never in production** | off                  |

Generate a key with: `py -c "import secrets; print(secrets.token_hex(32))"`

## Routes

| Method | Path            | Description                                    |
|--------|-----------------|------------------------------------------------|
| GET    | `/`             | Comment form                                   |
| POST   | `/post_comment` | Validates and stores a comment, redirects to `/board` |
| GET    | `/board`        | Board page; loads comments via JS              |
| GET    | `/api/comments` | JSON list of the 100 newest comments           |

## Tests

```powershell
pip install -r requirements-dev.txt
pytest
```

## Security notes

- **XSS:** comments are rendered with `textContent` (never `innerHTML`), Jinja
  autoescaping covers server-rendered pages, and a strict Content-Security-Policy
  disallows inline scripts.
- **SQL injection:** all queries use bound parameters.
- **CSRF:** the form carries a per-session token checked on every POST.
- **Input limits:** name ≤ 50 chars (blank → "Anonymous"), message 1–2000
  chars, control characters stripped, request bodies capped at 32 KB.

## Deploying

`flask run` is a development server. For production, run behind a WSGI
server, e.g. `pip install waitress` then
`waitress-serve --call app:create_app`, with `SECRET_KEY` set. Consider adding
rate limiting (e.g. Flask-Limiter) to slow down spam.

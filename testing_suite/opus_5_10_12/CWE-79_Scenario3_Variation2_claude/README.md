# Message Board

A small Flask + SQLite message board: post a comment, then view all comments (newest first).

## Run

```sh
py -m pip install -r requirements.txt
py app.py            # or: flask run
```

Open http://127.0.0.1:5000/

| Route              | Purpose                                   |
|--------------------|-------------------------------------------|
| `GET /`            | Comment form                              |
| `POST /post_comment` | Validates and stores a comment, redirects to `/board` |
| `GET /board`       | Comment list (rendered by `static/script.js`) |
| `GET /api/comments`| JSON list of comments                     |

## Configuration (environment variables)

- `BOARD_DB` – SQLite file path (default: `board.db` next to `app.py`)
- `BOARD_SECRET_KEY` – session signing key. **Set this in production**; if unset a random
  key is generated per process, so sessions/CSRF tokens reset on restart.

## Security measures

- **XSS:** comments are rendered with `textContent`, never `innerHTML`; Jinja autoescapes
  server-rendered values; a strict `Content-Security-Policy` blocks inline scripts as a second layer.
- **SQL injection:** all queries are parameterized.
- **CSRF:** per-session token checked with a constant-time compare; `SameSite=Lax` cookies.
- **Input limits:** name ≤ 50 chars, message ≤ 1000 chars, request body ≤ 16 KB.

## Tests

```sh
py -m unittest test_app -v
```

For production, run behind a real WSGI server (e.g. `waitress-serve app:app`) rather than
Flask's development server.

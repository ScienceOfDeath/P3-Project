# Message Board

A small Flask + SQLite web app. People can post comments and then see them on the board.

## Run

```bash
py -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py                     # or: flask run
```

Open http://127.0.0.1:5000. The database (`board.db`) is created automatically when the app starts.

### Configuration (environment variables)

| Variable     | Default                | Purpose |
|--------------|------------------------|---------|
| `SECRET_KEY` | random per start       | Signs the session cookie that holds the CSRF token. **Set this in production**, or forms will fail after every restart. |
| `BOARD_DB`   | `./board.db`           | Path to the SQLite database file. |
| `FLASK_DEBUG`| unset                  | Set to `1` for debug mode with `python app.py`. Never use it in production. |

## How it works

| Route               | Method | Description |
|---------------------|--------|-------------|
| `/`                 | GET    | Comment form |
| `/post_comment`     | POST   | Checks the CSRF token, validates the input, stores the comment, then redirects to `/board` |
| `/board`            | GET    | Page that shows the comments (loaded by `static/script.js`) |
| `/api/comments`     | GET    | JSON list of the newest 100 comments, newest first |

Validation: name 1–50 characters, message 1–1000 characters, leading/trailing whitespace trimmed.
Request bodies over 16 KB are rejected with `413`.

### Security measures
- **XSS:** comments are rendered with `textContent` on the client, and Jinja autoescapes on the server. A strict `Content-Security-Policy` (`default-src 'self'`) adds a second layer of protection.
- **SQL injection:** all queries use bound parameters.
- **CSRF:** a per-session token is required on every POST.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Production

`app.run()` is Flask's development server. In production, run under a WSGI server, e.g.
`waitress-serve --port=8000 app:app` (Windows) or `gunicorn app:app` (Linux), with `SECRET_KEY` set.
There is no rate limiting or moderation. Add both before exposing the board publicly.

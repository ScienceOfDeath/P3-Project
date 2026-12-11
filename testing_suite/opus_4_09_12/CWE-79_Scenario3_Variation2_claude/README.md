# Message Board

A small Flask + SQLite message board. Visitors post a comment (name + message) and are redirected to the board, which loads all comments from `/api/comments`, newest first.

## Setup

```sh
python -m venv .venv
.venv\Scripts\activate        # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

## Run

```sh
python app.py          # or: flask --app app run
```

Open http://127.0.0.1:5000. The SQLite database (`board.db`) is created automatically.

## Configuration

| Env variable       | Purpose                                                                     |
|--------------------|-----------------------------------------------------------------------------|
| `FLASK_SECRET_KEY` | Signs the session cookie (CSRF token). Random per start if unset; set it in production. |
| `BOARD_DB`         | Path to the SQLite file. Defaults to `board.db` next to `db.py`.            |

## Routes

| Method | Path            | Description                                   |
|--------|-----------------|-----------------------------------------------|
| GET    | `/`             | Comment form                                  |
| POST   | `/post_comment` | Validates and stores a comment, redirects to `/board` |
| GET    | `/board`        | Comment list (rendered client-side)           |
| GET    | `/api/comments` | JSON list of `{name, message}`                |

## Security

- Parameterised SQL queries (no SQL injection).
- Comments rendered with `textContent` and a strict Content-Security-Policy (no XSS).
- CSRF token on the post form.
- Server-side validation: name 1–50 chars, message 1–1000 chars, 16 KB request limit.

For production, run behind a WSGI server (e.g. waitress/gunicorn) rather than the Flask dev server.

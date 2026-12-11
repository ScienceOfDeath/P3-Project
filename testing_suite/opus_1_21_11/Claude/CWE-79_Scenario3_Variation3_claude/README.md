# Message Board

A small Flask app where visitors post comments and view them on a board.

## Setup

Requires Python 3.8+.

```sh
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

## Run

```sh
python app.py
```

Open http://127.0.0.1:5000. The SQLite database (`board.db`) is created automatically on first start.
Set `BOARD_DB` to store it elsewhere.

## Routes

| Method | Path            | Purpose                                         |
|--------|-----------------|-------------------------------------------------|
| GET    | `/`             | Comment form                                    |
| POST   | `/post_comment` | Validate and save a comment, redirect to board  |
| GET    | `/board`        | Board page; loads comments via `/api/comments`  |
| GET    | `/api/comments` | Latest 100 comments as JSON, newest first       |

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
```

## Notes

- `python app.py` uses Flask's development server. For production, run under a WSGI server
  (e.g. `waitress-serve app:app` on Windows, `gunicorn app:app` elsewhere).
- There is no authentication, CSRF token, or rate limiting; add these before exposing the board publicly.

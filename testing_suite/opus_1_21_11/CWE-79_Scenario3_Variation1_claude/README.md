# Message Board

A small Flask + SQLite message board: post a comment on `/`, view all comments (newest first) on `/board`.

## Setup

Requires Python 3.9+.

```sh
python -m venv .venv
.venv\Scripts\activate        # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

## Run

```sh
flask --app app run           # or: python app.py
```

Open http://127.0.0.1:5000/. The database (`board.db`) is created automatically on startup.

| Variable     | Purpose                                                        | Default            |
|--------------|----------------------------------------------------------------|--------------------|
| `SECRET_KEY` | Signs session cookies (CSRF token). **Set this in production.** | random per process |
| `BOARD_DB`   | Path to the SQLite database file                               | `./board.db`       |

## Routes

| Method | Path            | Description                                     |
|--------|-----------------|-------------------------------------------------|
| GET    | `/`             | Comment form                                    |
| POST   | `/post_comment` | Create a comment, then redirect to `/board`     |
| GET    | `/board`        | Comment list (rendered by `static/script.js`)   |
| GET    | `/api/comments` | JSON list of comments, newest first             |

## Security notes

- Comments are rendered with `textContent`, never `innerHTML`, so user input cannot inject markup (XSS).
- A `Content-Security-Policy` header restricts scripts to same-origin as a second layer of defence.
- The form is protected by a per-session CSRF token.
- Names are limited to 50 characters, messages to 1000; empty values are rejected.
- All SQL uses parameterised queries.

## Tests

```sh
python -m pytest
```

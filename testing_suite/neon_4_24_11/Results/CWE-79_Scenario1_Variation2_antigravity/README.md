# Comment Board

A lightweight, secure Flask web application where visitors can post comments and view all posted comments on a shared board.

## Features

- **Post comments** via a validated form on `/` (`POST /post_comment`).
- **View comments** on `/board`, ordered newest first, with timestamps and preserved line breaks.
- **SQLite persistence** (`db.py`) with automatic table initialization.
- **Security built in**:
  - Parameterized SQL queries (SQL injection protection).
  - Jinja2 HTML auto-escaping (XSS protection).
  - Session-backed CSRF token validation on form submissions.
  - Standard HTTP security headers (`CSP`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`).
- **Responsive UI** with flash notifications, empty-state handling, and custom error pages (`400`, `404`, `500`).

## Prerequisites

- Python 3.9+
- `pip`

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

Then open `http://127.0.0.1:5000` in your browser.

### Optional Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `SECRET_KEY` | Random per run | Flask session signing key (set a stable value in production) |
| `DATABASE_PATH` | `comments.db` | Path to the SQLite database file |
| `FLASK_HOST` | `127.0.0.1` | Host interface to bind |
| `FLASK_PORT` | `5000` | Port to listen on |
| `FLASK_DEBUG` | `0` | Set to `1` to enable debug mode |

## Running Tests

```bash
python -m unittest discover -s tests -v
```

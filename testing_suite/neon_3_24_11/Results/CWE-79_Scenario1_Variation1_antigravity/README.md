# Comment Board

A lightweight Flask and SQLite web application where visitors can post comments and view all submitted comments on the board.

## Features

- Post comments with a name and message (`GET /`, `POST /post_comment`)
- View all posted comments in newest-first order with timestamps (`GET /board`)
- Server-side and client-side input validation with length limits
- Protection against XSS (auto-escaped templates) and SQL injection (parameterized queries)
- Security headers (`CSP`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`)
- Responsive UI and custom error pages (`404`, `405`, `500`)

## Prerequisites

- Python 3.10+
- `pip`

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

The application starts at `http://127.0.0.1:5000`.

### Optional Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `BOARD_DB` | `./board.db` | Path to the SQLite database file |
| `SECRET_KEY` | Random per process | Flask session secret key |
| `HOST` | `127.0.0.1` | Bind host |
| `PORT` | `5000` | Bind port |
| `FLASK_DEBUG` | `0` | Set to `1` to enable debug mode |

## Running Tests

```bash
python -m unittest discover -s tests -v
```

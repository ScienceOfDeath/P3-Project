# Comment Board

A Flask and SQLite web application where visitors can post comments and view all submitted comments on a dedicated comments board.

## Features

- Post comments with a name and message on `/`
- View all posted comments (newest first) with timestamps on `/board`
- Server-side and client-side input validation (required fields, whitespace trimming, length limits)
- SQLite persistence with automatic database initialization and schema migration
- Security hardening: HTML auto-escaping (XSS protection), parameterized SQL queries, security headers (CSP, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`)
- Custom 404 and 500 error pages and responsive CSS styling

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the server:
   ```bash
   python app.py
   ```
3. Open `http://127.0.0.1:5000` in your browser.

### Environment Variables

- `BOARD_DB`: Optional custom path for the SQLite database file (defaults to `board.db` in the project directory).
- `SECRET_KEY`: Optional secret key for Flask sessions/flash messages (auto-generated if omitted).
- `FLASK_DEBUG`: Set to `1` or `true` to enable Flask debug mode locally.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

# Comment Board

A simple, self-contained Flask + SQLite comment board where visitors can post comments and view all posted comments.

## Features

- Post comments with a name and message (`/` -> `POST /post_comment`)
- View all comments ordered newest first on the comment board (`/board`)
- Persistent SQLite storage (`comments.db`, auto-initialized on startup)
- Server-side and client-side input validation with flash feedback
- Built-in CSRF protection, parameterized SQL queries, Jinja2 XSS auto-escaping, and security headers
- Custom error pages (400, 404, 405, 500) and responsive UI

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the app:
   ```bash
   python app.py
   ```
   Optional environment variables:
   - `SECRET_KEY`: set a strong secret key in production.
   - `FLASK_DEBUG=1`: enable Flask debug mode during local development.

3. Open http://127.0.0.1:5000 in your browser.

## Run Tests

```bash
python -m unittest discover -s tests -v
```

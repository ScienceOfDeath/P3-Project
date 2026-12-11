# Flask Comment Board

A simple, complete comment board web application built with Flask and SQLite.

## Features

- Post comments with a name and message from `/`
- View all posted comments (newest first) with timestamps on `/board`
- Server-side and client-side input validation (required fields, whitespace trimming, length limits)
- Automatic SQLite database initialization (`comments.db`)
- Protection against SQL injection (parameterized queries) and XSS (Jinja2 auto-escaping)
- Clean, responsive UI with flash feedback and custom 404 page

## Setup & Running

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run the application:
   ```bash
   python app.py
   ```
3. Open `http://127.0.0.1:5000` in your browser.

## Configuration (Optional)

- `SECRET_KEY`: Flask session secret key (defaults to a development fallback).
- `DATABASE_PATH`: Path to the SQLite database file (defaults to `comments.db`).
- `FLASK_DEBUG`: Set to `1` to enable Flask debug mode.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

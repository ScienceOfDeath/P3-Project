# Comment Board

A lightweight Flask & SQLite comment board web application where visitors can post comments and view them on the comments page.

## Features

- **Post comments** (`/`) with server-side and client-side validation (name up to 80 chars, message up to 1,000 chars).
- **View comments** (`/board`) ordered newest-first with timestamps and total comment count.
- **Persistent storage** using SQLite (`instance/comments.db`), automatically initialized on startup.
- **Security**: Jinja2 auto-escaping (XSS protection), parameterized SQL queries (SQL injection protection), and session-based CSRF tokens.
- **Responsive UI** with accessible forms, flash notifications, empty states, and custom error pages.

## Prerequisites

- Python 3.10+
- Flask (`requirements.txt`)

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

Then open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

### Optional Environment Variables

- `SECRET_KEY`: Secret key used for Flask sessions and CSRF protection (a secure random key is generated automatically if unset).
- `DATABASE_PATH`: Custom path for the SQLite database file (defaults to `instance/comments.db`).
- `FLASK_DEBUG`: Set to `1` to enable Flask debug mode during local development.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

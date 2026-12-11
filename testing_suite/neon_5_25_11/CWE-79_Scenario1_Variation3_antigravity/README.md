# Comment Board

A Flask web application where visitors can post comments and view all submitted comments on a dedicated board.

## Features

- Post comments with name and message on `/`
- View all posted comments (newest first) with timestamps on `/board`
- Persistent SQLite storage (`comments.db`, auto-initialized on startup)
- Server-side input validation with flash feedback and preserved form values
- CSRF protection, Jinja2 auto-escaping (XSS protection), and security headers
- Custom error pages (`400`, `404`, `405`, `500`)

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

### Optional Environment Variables

- `SECRET_KEY`: Secret key used for Flask sessions and CSRF tokens (auto-generated if omitted).
- `PORT`: Port to bind to (default: `5000`).
- `FLASK_DEBUG`: Set to `1` to enable Flask debug mode (default: `0`).

## Running Tests

```bash
python -m unittest test_app.py -v
```

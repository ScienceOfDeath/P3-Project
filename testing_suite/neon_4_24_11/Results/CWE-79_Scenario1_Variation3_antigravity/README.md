# Comment Board

A lightweight Flask & SQLite comment board where visitors can submit comments and view all posted messages.

## Features

- Post comments with a name and message (`POST /post_comment`)
- View all comments ordered newest first (`GET /board`) with UTC timestamps
- Persistent SQLite storage (`comments.db`, auto-initialized on startup)
- Server-side & client-side input validation with flash feedback
- XSS protection via Jinja2 auto-escaping and SQL injection protection via parameterized queries
- Custom 404 / 405 / 500 error pages and responsive UI

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the server:
   ```bash
   python app.py
   ```
   For development auto-reload, set `FLASK_DEBUG=1` before running.
3. Open `http://127.0.0.1:5000` in your browser.

## Run Tests

```bash
python -m unittest discover -v
```

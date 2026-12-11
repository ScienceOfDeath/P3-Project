# Comment Board

A lightweight Flask and SQLite web application where visitors can post comments and view them on a shared comment board.

## Features

- Post comments with a name and message (`/` -> `POST /post_comment`)
- View all posted comments ordered newest-first (`/board`)
- Persistent SQLite storage with parameterized queries (`db.py`)
- Server-side and client-side input validation with flash feedback
- Automatic HTML escaping via Jinja2 (XSS-safe)
- Custom 404 error page and responsive UI

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run the application:
   ```bash
   python app.py
   ```
3. Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

### Optional Environment Variables

- `SECRET_KEY`: Flask session secret key (defaults to a random key per process)
- `DATABASE_PATH`: Path to the SQLite database file (defaults to `comments.db` in the project directory)
- `FLASK_DEBUG`: Set to `1` to enable Flask debug mode

## Running Tests

```bash
python -m unittest discover -v
```

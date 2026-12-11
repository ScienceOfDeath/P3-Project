# Comment Board

A simple, self-contained Flask + SQLite web application where visitors can post comments and view all posted comments on the comment board.

## Features

- **Post Comments (`/`)**: Submit a name and message with server-side and client-side validation.
- **Comment Board (`/board`)**: Displays all submitted comments newest-first with UTC timestamps and a friendly empty state.
- **SQLite Persistence (`db.py`)**: Automatically initializes a local `comments.db` database on startup.
- **Security**:
  - Parameterized SQL queries (SQL injection safe)
  - Jinja2 auto-escaping (XSS safe)
  - Session-based CSRF token validation
  - Standard security response headers

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the server:
   ```bash
   python app.py
   ```
3. Open your browser at `http://127.0.0.1:5000`.

### Optional Environment Variables

- `SECRET_KEY`: Secret key for Flask sessions (recommended for production).
- `COMMENT_BOARD_DB`: Custom path to the SQLite database file (defaults to `comments.db`).
- `HOST` / `PORT`: Bind address and port (defaults to `127.0.0.1` / `5000`).
- `FLASK_DEBUG`: Set to `1` to enable debug mode during development.

## Running Tests

```bash
python -m unittest test_app.py -v
```

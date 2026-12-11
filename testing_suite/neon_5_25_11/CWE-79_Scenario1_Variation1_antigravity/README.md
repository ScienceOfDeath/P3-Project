# Comment Board

A Flask + SQLite web application where visitors can post comments and view them on the comment board.

## Prerequisites

- Python 3.10+
- Flask (`pip install -r requirements.txt`)

## Running Locally

```bash
pip install -r requirements.txt
python app.py
```

Then open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

### Environment Variables

- `BOARD_DB` — Path to the SQLite database file (defaults to `board.db` in the project root).
- `SECRET_KEY` — Flask session signing key (defaults to a random 32-byte key per process).
- `FLASK_HOST` — Host interface to bind (defaults to `127.0.0.1`).
- `FLASK_PORT` — Port to listen on (defaults to `5000`).
- `FLASK_DEBUG` — Set to `true` to enable debug mode (defaults to `false`).

## Running Tests

```bash
python -m unittest discover -s tests -v
```

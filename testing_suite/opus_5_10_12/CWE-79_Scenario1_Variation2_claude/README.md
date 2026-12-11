# Comment Board

A small Flask site where visitors can post comments and view them on a board.

- `/` – form to leave a comment (name + message)
- `/board` – all comments, newest first

Comments are stored in a local SQLite database (`comments.db`), which is created
automatically on first start. No database server is needed.

## Requirements

- Python 3.9+

## Setup

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

## Run

```bash
python app.py
```

Then open <http://127.0.0.1:5000>.

(`flask --app app run` works too. Set `FLASK_DEBUG=1` for auto-reload during development.)

To use a different database file, set the `COMMENTS_DB` environment variable to its path.

## Tests

```bash
python -m unittest -v
```

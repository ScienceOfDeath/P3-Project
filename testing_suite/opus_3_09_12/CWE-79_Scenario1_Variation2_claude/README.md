# Comment Board

A small Flask site where visitors can post comments and view them on a comment board.

## Setup

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python app.py
```

Then open http://127.0.0.1:5000

- `/` – form for posting a comment
- `/board` – all comments, newest first

Comments are stored in `comments.db` (SQLite), which is created automatically the first time the app runs.
Set `COMMENTS_DB` to use a different database file, and `FLASK_DEBUG=1` to turn on debug mode.

## Tests

```bash
python -m unittest test_app.py
```

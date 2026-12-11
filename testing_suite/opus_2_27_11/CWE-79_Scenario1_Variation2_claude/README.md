# Comment Board

A small Flask site where visitors can post comments and read everyone's comments on a board page.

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

Then open http://127.0.0.1:5000.

- `/`: form to post a comment
- `/board`: all comments, newest first

Comments are stored in `comments.db`, a SQLite file next to `app.py`. It is created automatically on first start. Set `COMMENTS_DB=/path/to/file.db` to store it somewhere else, or `FLASK_DEBUG=1` to turn on debug mode while developing.

## Tests

```bash
python -m unittest test_app.py -v
```

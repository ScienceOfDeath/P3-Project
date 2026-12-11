# Comment Board

A small Flask app where visitors can post comments and read them on a board.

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

- `/`      – form to post a comment
- `/board` – all comments, newest first

Comments are stored in `comments.db` (SQLite), which is created automatically
on first start. Set the `COMMENTS_DB` environment variable to use a different file.

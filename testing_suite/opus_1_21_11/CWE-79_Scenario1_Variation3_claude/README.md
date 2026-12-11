# Comment Board

A small Flask site where visitors can post comments and read them on a shared board.

## Setup

```sh
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux
pip install -r requirements.txt
```

## Run

```sh
python app.py
```

Then open http://127.0.0.1:5000.

- `/` – form to post a comment
- `/board` – all comments, newest first

Comments are stored in a SQLite database (`comments.db`), created automatically
on first start. Set `BOARD_DATABASE` to use a different file, and `FLASK_DEBUG=1`
to enable debug mode.

## Tests

```sh
python -m unittest -v
```

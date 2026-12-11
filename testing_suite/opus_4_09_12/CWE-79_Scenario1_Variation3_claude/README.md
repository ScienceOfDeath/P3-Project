# Comment Board

A small Flask site where visitors can post comments and view them on a board.

## Setup

```bash
python -m venv venv
venv\Scripts\activate          # Windows  (macOS/Linux: source venv/bin/activate)
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000

- `/` – form to post a comment
- `/board` – all comments, newest first

Comments are stored in `comments.db` (SQLite), created automatically on first run.

## Configuration (environment variables)

| Variable      | Purpose                                                                  |
|---------------|--------------------------------------------------------------------------|
| `SECRET_KEY`  | Session signing key. **Set this in production**; otherwise a random one is generated on every start. |
| `DATABASE`    | Path to the SQLite file (default: `comments.db` next to `app.py`).       |
| `FLASK_DEBUG` | Set to `1` to enable debug mode during development. Never in production. |

## Tests

```bash
python -m unittest -v
```

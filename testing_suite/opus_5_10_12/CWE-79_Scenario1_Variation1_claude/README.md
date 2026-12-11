# Comment Board

A small Flask + SQLite site where visitors can post comments and read them on the board.

## Setup

```bash
py -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python app.py                    # or: flask --app app run
```

Open http://127.0.0.1:5000. The database (`board.db`) is created automatically.

| Route           | Description                          |
|-----------------|--------------------------------------|
| `/`             | Form to post a comment               |
| `/post_comment` | POST target; validates and saves     |
| `/board`        | All comments, newest first           |

## Configuration (environment variables)

- `SECRET_KEY`: **set this in production.** It signs the session cookie that holds the CSRF token.
  If you don't set it, a random key is generated at startup, so open forms stop working after a restart.
- `BOARD_DB`: path to the SQLite file (default: `board.db` next to `app.py`).
- `FLASK_DEBUG=1`: enable debug mode when running `python app.py`.

## Tests

```bash
python test_app.py
```

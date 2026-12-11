# Comment Board

A small Flask + SQLite site where visitors can post comments and read them on the board.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

## Run

```bash
python app.py                 # or: flask --app app run
```

Open http://127.0.0.1:5000. The database (`board.db`) is created automatically.

| Environment variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Signs session cookies (used for CSRF tokens). Set a fixed value in production; otherwise a random one is generated on each start. |
| `BOARD_DB` | Path to the SQLite database file. Defaults to `board.db` next to `app.py`. |

## Tests

```bash
python -m unittest test_app -v
```

# Message Board

This Flask app stores comments in SQLite and displays them newest first. Posting a comment opens the board with the new comment at the top.

## Run locally

With Python 3.9 or later, run these commands from the project directory.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

On macOS or Linux, use `.venv/bin/python` for the last two commands. Open `http://127.0.0.1:5000/` to write a comment or `http://127.0.0.1:5000/board` to view the board.

The app creates `board.db` in the project directory on first run. Set `BOARD_DB` before starting the app to use a SQLite file in another existing directory.

`GET /api/comments` returns the same newest-first list as JSON, with `name` and `message` fields.

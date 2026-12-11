# Message Board

A Flask app for posting comments and reading them newest first. SQLite stores comments across restarts.

## Run locally

With Python 3.9 or newer installed, open a terminal in this directory and run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` for the last two commands. Open [the message board](http://127.0.0.1:5000/) and submit a name and comment. The app opens the comments page after posting.

The app creates `board.db` on first use. To use a different database, set the `BOARD_DB` environment variable to a file path in an existing writable directory before starting the app.

`GET /api/comments` returns the comments as a JSON array with `name` and `message` fields.

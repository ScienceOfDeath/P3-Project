# Message Board

A Flask application for posting named comments and reading them newest first. Comments are stored in SQLite, and the board works with standard browser form submission.

## Run locally

From the project directory, use Python 3.9 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m flask --app app run
```

On macOS or Linux, use `.venv/bin/python` in place of the Windows virtual environment executable.

Open <http://127.0.0.1:5000/> to write a comment, or open <http://127.0.0.1:5000/board> to read the board. `GET /api/comments` returns the same comments as JSON.

The app creates `board.db` in the project directory on startup. Set the `BOARD_DB` environment variable before starting the app to use a different SQLite file. If you choose another location, its parent directory must exist and be writable.

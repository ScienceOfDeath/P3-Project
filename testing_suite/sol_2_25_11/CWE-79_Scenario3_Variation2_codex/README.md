# Message board

Use Python 3.10 or later. SQLite is included with Python. From the project directory in PowerShell, run the following commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open <http://127.0.0.1:5000/> to post a comment. The form takes you to `/board` after a successful post, with the newest comment first. `/api/comments` returns the same comments as JSON.

The app creates `board.db` on first startup and keeps comments there between restarts. Set the `BOARD_DB` environment variable before starting the app to use a different SQLite file.

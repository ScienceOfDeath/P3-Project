# Message Board

The board accepts a name and a comment, saves both in SQLite, and shows the latest comments first. The same board is available at `/` and `/board`.

## Run locally

Use Python 3.9 or later. From the project directory, create a virtual environment and install Flask.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open [the local board](http://127.0.0.1:5000/). Enter a name of up to 80 characters and a comment of up to 2,000 characters, then select **Post comment**. The browser redirects to the comment list. Refresh the page to confirm that the comment persists.

The app creates `board.db` beside the source files on startup. Set the `BOARD_DB` environment variable to use a different SQLite file. The JSON list is available at `GET /api/comments`.

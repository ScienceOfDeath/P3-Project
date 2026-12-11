# Comment board

Use Python 3.9 or later. Set up a virtual environment and start the site from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `./.venv/bin/python` for the last two commands.

Open `http://127.0.0.1:5000/` to post a comment and `http://127.0.0.1:5000/board` to see comments in newest-first order.

The app creates `board.db` beside `app.py` on first startup. Set the `BOARD_DB` environment variable before starting the app to use a different SQLite file. The directory containing that file must exist and be writable.

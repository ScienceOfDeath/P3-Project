# Message board

Use Python 3.9 or newer. From the project directory on Windows, run these commands in PowerShell.

```powershell
python -m venv .venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` in place of `.\venv\Scripts\python.exe`.

Open [the comment form](http://127.0.0.1:5000/) to post. A successful submission opens [the board](http://127.0.0.1:5000/board), where the newest comment appears first.

The app creates `board.db` beside `app.py` on startup. Set the `BOARD_DB` environment variable before starting the app to use another SQLite file in an existing writable directory. Comments stay in that file between restarts.

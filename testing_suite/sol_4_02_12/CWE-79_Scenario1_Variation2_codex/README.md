# Comment board

Use Python 3.9 or later. From the project directory in Windows PowerShell, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the comment form](http://127.0.0.1:5000/) in your browser. Enter a name and a comment, then select **Post comment**. The browser opens the [comments page](http://127.0.0.1:5000/board), where saved comments appear newest first.

The app creates `instance/comments.sqlite3` automatically on first use and keeps submitted comments there across server restarts. SQLite is included with Python.

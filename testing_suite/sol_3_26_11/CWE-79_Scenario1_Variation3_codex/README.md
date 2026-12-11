# Comment Board

Install Python 3.9 or newer. From the project directory, create a virtual environment, install Flask, and start the local server.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `python3 -m venv .venv` and `.venv/bin/python` for the remaining commands.

Open [the comment form](http://127.0.0.1:5000/). Enter a name and a comment, then choose **Post comment**. The [comments page](http://127.0.0.1:5000/board) shows the newest posts first.

The app automatically creates `instance/comments.sqlite3` on the first board visit or successful submission. That file stores the comments between server restarts.

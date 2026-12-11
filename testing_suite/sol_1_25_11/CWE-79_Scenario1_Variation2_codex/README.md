# Comment board

Visitors can submit a name and a comment from the homepage or the comments page. After posting, they are taken to the comments page, where the newest comments appear first.

## Run locally

Use Python 3.9 or later. From this directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000/ in a browser. To open the comments page directly, go to http://127.0.0.1:5000/board.

The app creates `instance/comments.sqlite3` automatically when the board is first opened or a comment is posted. Keep this file to retain comments across restarts. For a shared deployment, serve the WSGI application `app:app` and give its process write access to a persistent instance directory.

## Run the checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

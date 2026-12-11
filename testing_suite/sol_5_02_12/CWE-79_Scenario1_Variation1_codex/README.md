# Comment board

Visitors can post a comment and see it immediately on the comments page. The board shows the newest comments first and stores them in SQLite between restarts.

## Run locally

Use Python 3.9 or newer with pip. From the project folder in PowerShell, run these commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app run
```

Open [the comment form](http://127.0.0.1:5000/) or [the comments page](http://127.0.0.1:5000/board). Stop the server with Ctrl+C.

## Serve the site

Run the app with Waitress on the host that will serve it.

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 app:app
```

Open http://127.0.0.1:8000 on that host. For public access, configure your hosting provider or an HTTPS reverse proxy to forward requests to Waitress.

The app automatically creates `board.db` beside `db.py`. Set the `BOARD_DB` environment variable before starting the server to use a different file. On a hosted server, choose a path in an existing writable directory on persistent storage so comments survive redeployments.

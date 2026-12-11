# Comment board

Visitors can post a name and comment at `/`. The site saves the comment in SQLite and opens `/board`, where comments appear newest first.

## Local setup

Install Python 3.10 or later. From the project folder, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open <http://127.0.0.1:5000/>. The app creates `board.db` in the project folder on first startup. You can point `BOARD_DB` at a different SQLite file in an existing, writable directory.

## Run on a host

Use the Waitress server from the same environment. This command listens on port 8000 on all network interfaces.

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=0.0.0.0:8000 app:app
```

Keep `BOARD_DB` on persistent storage so comments survive host restarts and redeployments. For public access, point your HTTPS reverse proxy at Waitress.

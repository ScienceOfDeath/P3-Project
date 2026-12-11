# Comment board

Visitors can leave a comment at `/`. The form requires a name of up to 80 characters and a comment of up to 2,000 characters. After posting, visitors are sent to `/board`, where comments appear newest first.

## Run locally

Install Python 3.10 or newer. From the project folder, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open `http://127.0.0.1:5000/` to post a comment or `http://127.0.0.1:5000/board` to read comments.

## Host the site

Run the app with Waitress. On Windows, run the following from the project folder. On Linux or macOS, use `.venv/bin/waitress-serve` from a virtual environment with the same requirements installed.

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 app:app
```

For public access, configure your hosting platform or HTTPS reverse proxy to forward requests to Waitress. Set the listen address and port to match your platform.

The app creates its SQLite database automatically in `instance/comments.sqlite3`. The server needs write access to the database directory. For hosting, set `COMMENT_BOARD_DATABASE` to an absolute file path on a persistent volume so comments survive redeploys.

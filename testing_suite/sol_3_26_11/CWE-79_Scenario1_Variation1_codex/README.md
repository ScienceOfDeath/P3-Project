# Comment Board

Visitors can write a comment at `/` and read posted comments at `/board`, newest first. Each post redirects to the comments page, so refreshing that page does not resubmit the comment.

## Run locally

Install Python 3.9 or newer and run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000.

## Host the board

Run Waitress on the host. This command binds to localhost on port 8080 and caps request bodies at 128 KiB. The app displays a form error for submissions above its 64 KiB limit that reach Flask.

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8080 --max-request-body-size=131072 app:app
```

For public access, configure your HTTPS reverse proxy to forward requests to that address. See the [Flask deployment guide for Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/).

The app creates `board.db` beside `app.py` at startup. Set the `BOARD_DB` environment variable to an absolute path to use a different location. Run the server with write access to the database directory and keep the database on persistent storage across restarts and deployments. SQLite is included with standard Python installations.

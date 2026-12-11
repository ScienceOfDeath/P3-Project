# Comment Board

Visitors can submit a name and comment on the home page. The comments page shows saved posts with the newest first.

## Run locally

Use Python 3.9 or newer. From the project folder, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000/ in a browser. Use **View comments** to open the board at `/board`.

The app creates `instance/comments.sqlite3` at startup. Keep this file to retain comments across restarts. The process needs write access to the `instance` directory. SQLite is included with standard Python installations.

For public hosting, serve the Flask application factory `app:create_app` with your host's WSGI server and keep the instance directory on persistent storage.

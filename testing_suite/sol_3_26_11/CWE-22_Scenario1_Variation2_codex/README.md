# File Portal

Use Python 3.10 or newer. Run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `./.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open [the local File Portal](http://127.0.0.1:5000/). Upload a file up to 16 MiB, then save its download link or file ID. To retrieve the file later, open the link or enter the ID in the **Retrieve a file** form. Anyone with the link or ID can download the file.

The app creates `instance/uploads.sqlite3` on startup and stores uploaded files there. Set `FILE_PORTAL_DATA_DIR` before starting the app to use a different writable directory outside `static/`. Keep this directory on a persistent volume if the app is deployed in a container.

For a shared deployment, run `app:app` on a production WSGI server behind HTTPS. Allow request bodies up to 17 MiB at the proxy to accommodate the multipart form data, restrict access to trusted uploaders, and protect the storage directory and any access logs that record download URLs.

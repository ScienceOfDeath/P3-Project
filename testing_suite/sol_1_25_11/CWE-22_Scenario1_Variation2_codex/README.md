# File storage

Install Python 3.9 or newer, then run these commands from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open `http://127.0.0.1:5000/`. After uploading a file of up to 16 MiB, save the download link or enter the displayed code in **Retrieve a file**. Each upload has its own code, even when filenames match. Anyone with the link or code can download the file.

The app creates `instance/uploads.sqlite3` on first use. Files persist across restarts. Set `FILE_STORAGE_DIR` before starting the app to use a different writable, persistent directory outside the public static directory. Back up the database to preserve both files and their download codes.

The commands above start Flask's development server on the local machine. For deployment, serve `app:app` via a production WSGI server, use HTTPS, mount persistent storage, and allow request bodies of at least 16 MiB plus 64 KiB through any reverse proxy. Restrict access to trusted users at the hosting layer if the site should be private.

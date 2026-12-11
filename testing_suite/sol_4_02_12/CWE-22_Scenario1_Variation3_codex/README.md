# File Storage

Use Python 3.9 or newer. From the project directory, create a virtual environment,
install the dependency, and start the app.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use `.venv/bin/python` for the last two commands.

Open [the file portal](http://127.0.0.1:5000/). Choose a file of up to 16 MiB
and select **Upload**. Select a filename under **Download files** to retrieve
it. Each upload has its own download link, including uploads with the same
filename. The file list and download links are shared by everyone who can
access the site.

The app creates `instance/uploads.sqlite3` on startup and stores the files and
their names there. Keep this database to retain your uploads across restarts.
Set the `FILE_STORAGE_DATABASE` environment variable before starting the app
to use a different local database path. The app creates the parent directory
if needed and needs write access to that directory.

# File storage

Install Python 3.9 or newer, then run these commands from this directory.

```text
python -m pip install -r requirements.txt
python app.py
```

Open [the file portal](http://127.0.0.1:5000). Choose a file and select **Upload**.
To download it, select its name under **Stored files**. The portal accepts files
up to 16 MiB each and keeps uploads with the same name as separate entries.

The app creates `instance/uploads.sqlite3` on startup. The database stores
both filenames and file contents. Keep it on persistent storage to retain
uploads across restarts and set `FLASK_UPLOAD_DATABASE` to an absolute path
to store it elsewhere. The process needs write access to the database directory.

The portal is shared. Anyone who can reach the site can upload and download
files. The development server started by the command above listens on loopback.

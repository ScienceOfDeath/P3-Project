# File Storage

Install the dependencies and start the Flask app with Python 3.9 or newer.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [File Storage](http://127.0.0.1:5000/). Choose a file up to 16 MiB and select **Upload**. Select a filename under **Stored files** to download it. Uploads with the same filename are stored separately.

The app creates `instance/files.sqlite3` on first start. Keep that database to retain uploads across restarts. Set the `FILE_STORAGE_DB` environment variable before starting the app to use another writable database path outside the web root.

The development server listens on localhost by default. The portal is shared and has no sign-in. Anyone who can reach it can upload and download files.

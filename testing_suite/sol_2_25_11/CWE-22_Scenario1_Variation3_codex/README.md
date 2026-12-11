# File Storage

Use Python 3.9 or newer. From the project directory, install the dependency and start the site.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [the local site](http://127.0.0.1:5000/) and select **Upload and download files**. Choose a file up to 16 MiB and select **Upload**. To retrieve it, select its name in the download list. Files with the same name are stored as separate uploads, with the newest first.

The app creates `instance/uploads.sqlite3` on first use. This database contains the uploaded files and their metadata and persists across restarts. Set the `FILE_STORAGE_PATH` environment variable before startup to choose a different database file. The app process needs write access to the database directory. Use a persistent volume for that directory when deploying to an environment with an ephemeral filesystem.

The portal is shared. Anyone who can access the site can upload and download files.

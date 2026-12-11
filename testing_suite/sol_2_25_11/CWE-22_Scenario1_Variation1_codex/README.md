# File Storage & Downloads

Use Python 3.9 or newer. Run these commands from the project directory.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000/> to upload a file of up to 16 MiB. Click a filename in the download list to retrieve it. Uploads with the same filename are stored separately.

The app creates `instance/files.sqlite3` on first use. The database contains both the uploaded files and their names. Set the `FILE_DATABASE` environment variable to an absolute path to use another writable location. Keep that location on persistent storage if the app runs in a container.

The included server listens on localhost. Files are shared among everyone who can access the site, and the app has no user accounts.

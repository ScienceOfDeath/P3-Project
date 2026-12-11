# File storage

Use Python 3.10 or later with `pip` and SQLite support. From the project directory, install the dependency and start Flask.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000/` to upload one file up to 10 MiB. The **Downloads** page lists saved files and provides a download link for each. Files with the same name have separate links.

Flask creates `instance/uploads.sqlite3` on the first upload or visit to **Downloads**. The database stores filenames and file contents across restarts. Set the `UPLOAD_DATABASE` environment variable to use a different database file on persistent storage. The app needs permission to write to the database and its containing directory.

The portal is shared with everyone who can reach the app. The development server started by `python app.py` listens on localhost.

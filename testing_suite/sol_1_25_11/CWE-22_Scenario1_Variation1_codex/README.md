# File Storage

Install Python 3.9 or newer, then run the following from the project directory.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000/> and select **Upload or download files**. Choose a file of up to 16 MiB and select **Upload**. To retrieve a file, select its name in the download list. Uploads with the same filename each have a separate download link.

The app creates its SQLite database at `instance/files.sqlite3` on first use. Set the `FILE_DATABASE` environment variable to an absolute file path to store it elsewhere. The app process needs write access to the database and its parent directory. Use a persistent volume for this path if the app runs in a container.

The included server binds to localhost by default. The portal is shared by everyone who can access the app.

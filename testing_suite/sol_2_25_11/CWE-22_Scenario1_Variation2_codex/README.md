# File Storage

Use Python 3.9 or later. From the project directory, install the dependency and start the Flask development server.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [the local file portal](http://127.0.0.1:5000/). Choose a file up to 16 MiB, select **Upload**, then select its name under **Available downloads** to retrieve it. Uploads with the same name appear as separate downloads.

The app creates `instance/uploads.sqlite3` when it starts. Give the app write access to the `instance` directory and preserve it to retain uploads across restarts. The portal is shared. Everyone who can access it can upload and download files. The development server binds to localhost by default.

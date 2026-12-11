# File Storage & Download Portal

Use Python 3.9 or later. From the project directory, install the dependency and start the local Flask server.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [the local site](http://127.0.0.1:5000/) and choose **Upload or download files**. Select a file up to 16 MiB and click **Upload**. Click its name in the list to download it. Each upload gets its own link, even when filenames match.

The app automatically creates `instance/uploads.sqlite3` on first use of the portal. Keep this database to retain uploads across restarts. The app process needs write access to the instance directory.

The portal is shared. Anyone who can reach the app can upload files and download files from the list.

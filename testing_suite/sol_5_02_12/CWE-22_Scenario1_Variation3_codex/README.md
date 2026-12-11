# File Storage

Install the dependencies and start the Flask development server with Python 3.9 or later.

    python -m pip install -r requirements.txt
    python app.py

Open [the local site](http://127.0.0.1:5000/) and select **Upload or download files**. Choose a file up to 16 MiB and select **Upload**. Select a filename under **Stored files** to download it. Uploads with the same name appear as separate entries.

The app creates the SQLite database at the Flask instance path, normally the project's instance/uploads.sqlite3. Keep that database to retain uploads across restarts. The app uses a shared file list that anyone who can reach the site can access.

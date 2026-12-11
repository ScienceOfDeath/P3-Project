# File storage

Use Python 3.9 or later. From the project directory, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app run
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). Choose a file up to 16 MiB and upload it. Save the retrieval code or download link from the confirmation page. To retrieve the file later, open the link or enter the code in the site's retrieval form. Anyone with the code or link can download the file.

The app creates `instance/uploads.sqlite3` on first use. It keeps files across restarts and assigns each upload its own code, including when filenames repeat. Set the `UPLOAD_DATABASE` environment variable before starting the app to use a different database location. The process needs write access to the database and its parent directory. Keep this directory on persistent storage for deployments.

The commands above start Flask's local development server. For a hosted deployment, use a production WSGI server, serve the app over HTTPS, and restrict access to the intended users at the hosting layer. Make sure the server and any proxy accept multipart request bodies up to 16 MiB plus 64 KiB of overhead. Treat retrieval URLs as credentials when configuring access logs.

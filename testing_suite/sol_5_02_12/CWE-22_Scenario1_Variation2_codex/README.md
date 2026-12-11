# File Storage

The portal lets anyone with access to the site upload files and download files from the shared list. It runs locally by default.

## Run locally

Install Python 3.9 or later. From the project directory, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the file portal](http://127.0.0.1:5000/). Choose a file, upload it, and select its name in the download list.

## Storage and configuration

The app creates `instance/uploads/` on the first upload. Files persist across restarts. Each upload gets a unique storage name, so uploading another file with the same name preserves both copies. Download names use filesystem-safe characters.

Set `FLASK_UPLOAD_FOLDER` to an absolute path for a different storage location. The app needs write access to this directory. Use a persistent volume for deployments with an ephemeral filesystem.

Set `FLASK_MAX_CONTENT_LENGTH` to the maximum request size in bytes. The default is 16 MiB, including the multipart form overhead.

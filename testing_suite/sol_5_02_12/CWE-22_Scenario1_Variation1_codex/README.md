# File Storage & Download Portal

Use Python 3.9 or later and run these commands from the project directory.

```sh
python -m venv .venv
```

Install the dependency and start the app in Windows PowerShell.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use the Python executable in `.venv/bin`.

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open `http://127.0.0.1:5000` and select **Upload or download a file**. After uploading, save the download link or ID. Anyone with the link or ID can retrieve that file. The upload request limit is 16 MiB, including form data.

The app creates `instance/uploads` on the first upload. Set the `UPLOAD_DIR` environment variable before starting the app to choose a different location. The app process needs read and write access to that directory. Use a persistent volume for `UPLOAD_DIR` if the app runs on a host with an ephemeral filesystem.

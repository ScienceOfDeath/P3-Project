# Message Board

A Flask application for posting and reading comments. Comments are stored in SQLite and listed newest first.

## Run locally

From the project directory, with Python 3.9 or later installed, create a virtual environment.

```sh
python -m venv .venv
```

In PowerShell, install the dependencies and start the app.

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

On macOS or Linux, use the following commands.

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) to post a comment. A successful submission opens the board at `/board`. A read-only JSON listing is available at `/api/comments`.

The app creates `board.db` on startup. Set the `BOARD_DB` environment variable before launching to use another SQLite file. The file's parent directory must already exist.

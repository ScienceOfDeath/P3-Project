# Comment Board

A Flask site where visitors can post comments and see the newest comments first.

## Local setup

Use Python 3.9 or later. From the project directory, create a virtual environment.

```sh
python -m venv .venv
```

On Windows PowerShell, install dependencies and start the app.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use these commands instead.

```sh
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python app.py
```

Open **http://127.0.0.1:5000**. Post from the home page or **View comments**.
After a successful submission, the comments page opens with your post at the top.

SQLite comes with Python. The app creates `board.db` in the project directory
and keeps comments there between restarts. Set `BOARD_DB` before starting the
app to use a different database file. Its parent directory must already exist
and be writable by the app.

For hosting with a WSGI server, use `app:app` and place the database on writable,
persistent storage shared by the server processes on that host.

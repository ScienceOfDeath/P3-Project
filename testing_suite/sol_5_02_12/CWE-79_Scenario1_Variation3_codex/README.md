# Comment Board

The home page and the comments page both accept posts. Each successful submission opens the comments page, which shows the newest comments first.

## Run on Windows

Use Python 3.9 or newer. From the project directory, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the home page](http://127.0.0.1:5000/) or [the comments page](http://127.0.0.1:5000/board).

## Run with Waitress

```powershell
.\.venv\Scripts\waitress-serve.exe --host=127.0.0.1 --port=8080 app:app
```

For a public deployment, place Waitress behind an HTTPS reverse proxy and keep the instance directory on persistent, writable storage. See the [Flask deployment guide for Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/).

The app creates `instance/comments.sqlite3` on first use. SQLite is included with Python, and reinstalling the Python packages leaves the comments database in place.

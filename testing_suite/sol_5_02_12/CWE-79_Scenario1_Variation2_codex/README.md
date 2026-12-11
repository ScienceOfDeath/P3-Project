# Comment board

Visitors can post a name and a comment from the home page. The Comments page shows posts newest first. Posts are public to anyone who can reach the site.

## Run locally

Use Python 3.10 or later. From the project directory, create a virtual environment and install the dependencies.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the comment form](http://127.0.0.1:5000/) and submit a comment. The form redirects to [the comments page](http://127.0.0.1:5000/board) and highlights the new post. Refresh the page to confirm that the submission was saved once.

## Serve with Waitress

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 app:app
```

For public hosting, put Waitress behind an HTTPS reverse proxy and give the app a writable, persistent volume. The app creates its SQLite database automatically in `instance/comments.sqlite3`. Set the `COMMENTS_DB` environment variable to an absolute file path to store it elsewhere. SQLite is included with Python.

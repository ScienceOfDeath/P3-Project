# Comment Board

Visitors can post a name and a comment from the homepage or the comments page. The board shows the newest comments first. SQLite stores comments across restarts.

## Run locally

With Python 3.10 or later installed, run these commands from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m waitress --listen=127.0.0.1:8000 app:app
```

Open [the homepage](http://127.0.0.1:8000/) or [the comments page](http://127.0.0.1:8000/board). On macOS or Linux, use `.venv/bin/python` in place of the Windows executable path.

The app creates `instance/comments.sqlite3` on first launch. For a hosted instance, set the `COMMENT_BOARD_DATABASE` environment variable to a file on a writable, persistent volume and use your hosting platform's port and HTTPS setup.

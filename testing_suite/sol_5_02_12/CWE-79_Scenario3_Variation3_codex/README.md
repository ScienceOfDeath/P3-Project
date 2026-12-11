# Message Board

The board stores comments in SQLite and displays the newest comments first.

## Run locally

From the project directory, with Python 3.9 or later installed:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the comment form](http://127.0.0.1:5000/). After posting, the browser opens the board at `/board`. A JSON feed is available at `/api/comments`.

The application creates `board.db` beside `app.py` when it first accesses the database. Set the `BOARD_DB` environment variable before launching to use a different file in an existing writable directory.

## Run tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

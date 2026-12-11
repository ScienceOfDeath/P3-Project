# Message board

The board stores comments in SQLite and displays the newest comments first.

## Run locally

From the project directory, create a Python 3.9+ virtual environment, install Flask, and start the app. On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app run
```

On macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app app run
```

Open [the comment form](http://127.0.0.1:5000/), enter a name and comment, and select **Post comment**. The app opens the board after saving the comment. Refreshing the board displays the saved comments without posting again.

The app creates `board.db` on startup. Set the `BOARD_DB` environment variable to use a different SQLite file in an existing directory. The `/api/comments` endpoint returns the same comments as JSON.

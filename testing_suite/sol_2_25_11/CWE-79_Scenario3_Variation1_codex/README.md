# Message board

The board uses Flask and SQLite. It displays the newest comments first.

## Run locally

Requires Python 3.9 or newer. From the project directory, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the message board](http://127.0.0.1:5000/). Write a comment and select **Post comment** to save it and open the board.

SQLite creates `board.db` automatically in the project directory. Set the `BOARD_DB` environment variable to use a different database file. An existing database from the starter app works with the same schema.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

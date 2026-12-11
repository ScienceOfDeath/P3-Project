# Message Board

The Flask app stores comments in SQLite and displays them newest first. It creates `board.db` on startup. Set `BOARD_DB` before starting the app to use a different database file.

## Run locally

With Python 3.9 or later, run these commands from the project directory.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:5000/](http://127.0.0.1:5000/) to post a comment. You can also visit `/board` to read comments or `/api/comments` to retrieve them as JSON.

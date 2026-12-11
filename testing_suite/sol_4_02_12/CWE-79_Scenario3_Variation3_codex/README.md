# Message Board

Install the dependencies and start the local server with Python 3.10 or later.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [the comment form](http://127.0.0.1:5000/). After posting, the app opens
[the board](http://127.0.0.1:5000/board) and shows the newest comments first.
[The comments API](http://127.0.0.1:5000/api/comments) returns the same list as JSON.

The app creates `board.db` beside `app.py` on first startup. Set the
`BOARD_DB` environment variable before launching the app to use another
database file. The file's parent directory must exist and be writable.

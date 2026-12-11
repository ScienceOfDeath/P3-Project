# Message Board

Install the dependency and start the app from this directory.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [the local message board](http://127.0.0.1:5000/) in a browser with JavaScript enabled. Enter a name and a message, then select **Post comment**. The app opens the board and shows the new comment first.

The app creates `board.db` beside `app.py` on first launch. Set `BOARD_DB` to a different file path to use a separate SQLite database.

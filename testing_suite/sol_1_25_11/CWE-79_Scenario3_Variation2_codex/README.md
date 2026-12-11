# Message Board

Install the dependency and start the app from this directory with Python 3.9 or later.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [the message board](http://127.0.0.1:5000/) to write a comment. Submitting the form opens the board with the newest comment first. The app creates `board.db` on startup and keeps comments across restarts. Set the `BOARD_DB` environment variable before startup to use another SQLite file.

The board is also available at `/board`. To read comments as JSON, use `GET /api/comments`.

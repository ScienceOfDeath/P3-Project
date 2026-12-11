# Message Board

The board stores comments in SQLite and shows the newest comments first. It runs with Python 3.9 or newer.

## Run locally

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [the local message board](http://127.0.0.1:5000), enter a name and a comment, and select **Post comment**. The app creates `board.db` on startup and reuses it on later launches. Set the `BOARD_DB` environment variable to use another SQLite file. You can also start the app with `python -m flask --app app run`.

The board is available at `/board`. A read-only JSON view is available at `/api/comments`.

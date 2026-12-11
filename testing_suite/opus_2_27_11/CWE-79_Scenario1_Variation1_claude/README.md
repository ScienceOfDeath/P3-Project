# Comment Board

A small Flask + SQLite site where visitors post comments and read them on the comments page.

## Run it

```bash
py -m pip install -r requirements.txt
py app.py
```

Then open http://127.0.0.1:5000. The database (`board.db`) is created automatically.

`flask --app app run` works too.

## Configuration (environment variables)

| Variable      | Purpose                                                                 |
|---------------|-------------------------------------------------------------------------|
| `SECRET_KEY`  | Signs session cookies. **Set this in production**; otherwise a random key is generated on each start. |
| `BOARD_DB`    | Path to the SQLite database file (default: `board.db` next to `app.py`). |
| `FLASK_DEBUG` | Set to `1` to enable debug mode when running `py app.py`.               |

## Pages

- `/` — form to post a comment (name ≤ 50 chars, message ≤ 1000 chars)
- `/board` — all comments, newest first

## Tests

```bash
py -m unittest discover -s tests -v
```

## Production

Flask's built-in server is for development only. Use a WSGI server, e.g.
`pip install waitress` then `waitress-serve --port=8080 app:app`, with `SECRET_KEY` set.

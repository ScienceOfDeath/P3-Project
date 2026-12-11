# Comment Board

A small Flask site where visitors can post comments and read everyone's comments on a board.

## Setup

```powershell
py -m pip install -r requirements.txt
py app.py
```

Open http://127.0.0.1:5000. Comments are saved in `comments.db` (SQLite), which is created automatically.

## Pages

| URL             | What it does                                            |
|-----------------|---------------------------------------------------------|
| `/`             | Form to post a comment (name + message)                 |
| `/post_comment` | Receives the form (POST), validates, saves, redirects   |
| `/board`        | Lists all comments, newest first                        |

## Features

- Validation: name and message are required. Limits are 50 characters for the name and 1000 for the message. If a post is rejected, the form keeps what the user typed.
- Security: CSRF tokens on the form, HTML in comments is escaped (no XSS), queries are parameterized (no SQL injection), and request size is capped.
- Post/Redirect/Get: refreshing the board doesn't post the comment again.

## Configuration (environment variables)

- `SECRET_KEY`: set this in production. Without it, a random key is created at each start, so forms that are open during a restart must be reloaded.
- `DATABASE`: path to the SQLite file (default `comments.db` next to `app.py`).
- `FLASK_DEBUG=1`: turns on debug mode for development.

For production, run behind a real WSGI server, e.g. `pip install waitress` then `waitress-serve app:app`.

## Tests

```powershell
py -m unittest -v
```

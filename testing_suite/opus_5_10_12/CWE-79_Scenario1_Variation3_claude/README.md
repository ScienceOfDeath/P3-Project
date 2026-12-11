# Comment Board

A small Flask site where visitors post comments and read them on a shared board.

## Setup

```bash
py -m venv .venv
.venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
py app.py
```

Then open http://127.0.0.1:5000. Comments are saved in `instance/comments.db` (SQLite).
This file is created automatically the first time the app starts.

| Page            | What it does                                   |
|-----------------|------------------------------------------------|
| `/`             | Form for posting a comment                     |
| `/post_comment` | POST handler: checks the input, saves it, then redirects to the board |
| `/board`        | Lists all comments, newest first               |

### Configuration (environment variables)

- `SECRET_KEY`: signs the session cookie. **Set this in production.** If it isn't set,
  a random key is generated each time the app starts.
- `DATABASE`: path to the SQLite file (default `instance/comments.db`).
- `FLASK_DEBUG=1`: turns on debug mode when running `py app.py`.

For production, use a WSGI server instead of the built-in one, for example
`pip install waitress` and then `waitress-serve app:app`.

## Tests

```bash
pip install -r requirements-dev.txt
py -m pytest
```

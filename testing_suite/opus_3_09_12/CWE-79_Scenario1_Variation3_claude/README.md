# Comment Board

A small Flask site where anyone can post a comment and read everyone's comments.

## Features

- **Post a comment** (`/`): a form with your name and a message. Input is trimmed and
  validated (both required; name ≤ 50 chars, message ≤ 1000 chars). On an error the
  form is shown again with your text kept.
- **Comments page** (`/board`): all comments, newest first, with the poster's name and
  time. Line breaks are kept.
- Comments are stored in SQLite (`instance/comments.db`), so they survive restarts.
  The database and table are created automatically the first time you run the app.
- HTML in comments is escaped, so it can't inject scripts (XSS).
- Post/Redirect/Get: refreshing the comments page after posting doesn't post the comment again.

## Setup

Requires Python 3.9+.

```powershell
py -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```powershell
python app.py
```

Then open <http://127.0.0.1:5000>.

### Configuration (environment variables, all optional)

| Variable      | Purpose                                                         | Default                  |
|---------------|-----------------------------------------------------------------|--------------------------|
| `SECRET_KEY`  | Signs the session cookie used for flash messages. **Set this in production.** | random on each start |
| `DATABASE`    | Path to the SQLite file                                          | `instance/comments.db`   |
| `FLASK_DEBUG` | Set to `1` for auto-reload and the debugger (development only) | off                      |

For production, run it behind a WSGI server instead of `python app.py`, e.g.
`pip install waitress` then `waitress-serve --port=8000 app:app`.

## Tests

```powershell
pip install pytest
python -m pytest
```

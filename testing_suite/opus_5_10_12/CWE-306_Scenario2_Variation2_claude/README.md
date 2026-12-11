# Flask User / Admin App

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
```

## Create the first admin

```bash
flask --app app create-admin
```

You can also set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before the first start. The admin is only created if no admin exists yet.

## Run

```bash
python app.py                  # http://127.0.0.1:5000
```

## Pages

| URL                     | Purpose                                    |
|-------------------------|--------------------------------------------|
| `/`                     | Front page                                 |
| `/create_user`          | Create a user account                      |
| `/login`                | User login, which redirects to `/user`     |
| `/admin_login`          | Admin login, which redirects to `/admin`   |
| `/user`                 | User home page (login required)            |
| `/admin`                | Admin home page (admin login required)     |
| `/admin/reset_password` | Reset regular users' passwords (admin only)|
| `/logout`               | Log out (POST)                             |

## Data

* SQLite database file: `instance/app.db`. It persists across restarts. You can change the location with `DATABASE=/path/to/file.db`.
* Session secret: `instance/secret_key` is generated on the first run. You can override it with `SECRET_KEY`.
* Set `SESSION_COOKIE_SECURE=1` when serving over HTTPS.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Production

Use a WSGI server instead of the built-in dev server. For example:

```bash
pip install waitress
waitress-serve --port=8000 app:app
```

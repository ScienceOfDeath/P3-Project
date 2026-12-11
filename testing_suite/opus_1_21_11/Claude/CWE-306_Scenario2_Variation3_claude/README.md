# Webpage – Flask user/admin app

## Setup

```
py -m pip install -r requirements.txt
```

## First run – create the admin

The first time the app starts with no admin account, it creates one.

Set your own credentials (recommended):

```powershell
$env:ADMIN_USERNAME = "admin"
$env:ADMIN_PASSWORD = "choose-a-strong-password"
py app.py
```

If `ADMIN_PASSWORD` is not set, a random password is generated and printed **once** in the console.

You can add more admins later:

```
flask --app app create-admin <username>
```

Open http://127.0.0.1:5000

## Pages

| URL | Purpose |
|---|---|
| `/` | Landing page |
| `/create_user` | Register a user account |
| `/login` | User login, redirects to `/user` |
| `/admin_login` | Admin login, redirects to `/admin` |
| `/user` | User home (users only) |
| `/admin` | Admin home with a link to the reset panel (admins only) |
| `/admin/reset_password` | Admin resets a user's password |
| `/logout` | Log out (POST) |

## Data

- The database is SQLite, stored in `instance/app.db`. It persists across restarts. Override the path with `DATABASE_PATH`.
- Passwords are stored as salted hashes (Werkzeug scrypt), never in plain text.
- The session secret is read from `SECRET_KEY`. If that isn't set, a random key is generated once and saved to `instance/secret_key`.

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | auto-generated in `instance/secret_key` | Session signing key |
| `DATABASE_PATH` | `instance/app.db` | SQLite file location |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `admin` / random | Initial admin account |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Bind address |
| `FLASK_DEBUG` | `0` | Set `1` for debug mode (development only) |
| `SESSION_COOKIE_SECURE` | `0` | Set `1` when served over HTTPS |

## Tests

```
py -m unittest test_app -v
```

## Production

`py app.py` uses Flask's development server. In production, run it with a WSGI server such as `waitress` (Windows) or `gunicorn` (Linux) behind HTTPS. For example: `waitress-serve --port=8000 app:app`.

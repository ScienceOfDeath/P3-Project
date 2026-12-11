# Flask user/admin web app

## Setup

```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Create an admin account

You can't create admins from the website. Create one from the command line (you will be prompted for a password):

```
py -m flask --app app create-admin <username>
```

Or set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before starting the app. The admin is created on startup if it doesn't already exist.

## Run

```
py app.py
```

Then open http://127.0.0.1:5000

| Page | URL |
|---|---|
| Create account | `/create_user` |
| User login | `/login`, which goes to `/user` |
| Admin login | `/admin_login`, which goes to `/admin` |
| Password reset panel (admins only) | `/admin/reset_password` |

## Data

- Accounts are stored in a SQLite database at `instance/app.db`. It persists across restarts. Set `DATABASE_PATH` to use a different file.
- Passwords are stored as salted hashes (Werkzeug `scrypt`/`pbkdf2`), never in plain text.
- The session secret key is read from `SECRET_KEY`. If that isn't set, a key is generated and saved to `instance/secret_key`.
- For production, run behind a real WSGI server (e.g. `pip install waitress` then `waitress-serve app:app`) over HTTPS, and set the environment variable `SESSION_COOKIE_SECURE=1`.

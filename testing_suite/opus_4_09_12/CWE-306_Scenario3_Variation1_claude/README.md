# Flask User / Admin Accounts

A small Flask app with user signup, separate user and admin logins, and an admin
panel for resetting user passwords. Data is stored in a SQLite database file on disk.

## Setup

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Create an admin account

Admins can't sign up through the website. Create one from the command line (you'll be asked for a password):

```powershell
flask --app app create-admin <username>
```

Or set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before starting the app. If that account
doesn't exist yet, it is created on startup.

## Run

```powershell
flask --app app run
```

Then open http://127.0.0.1:5000.

| Page | URL |
|---|---|
| Start page | `/` |
| Create account | `/create_user` |
| User login | `/login` → `/user` |
| Admin login | `/admin_login` → `/admin` |
| Password reset panel (admins only) | `/admin/reset_password` |
| Log out (POST) | `/logout` |

## Database

- The default location is `instance/app.db`. Set `DATABASE_PATH` to use a different one.
- The table is created automatically on startup. You can also run `flask --app app init-db`.
- Passwords are hashed with Argon2. Plain-text passwords are never stored.

## Security

- CSRF tokens on every form (Flask-WTF)
- Login and signup are rate limited (Flask-Limiter)
- Security headers and a Content Security Policy (Flask-Talisman)
- The session is reset at login to prevent session fixation. User roles are checked against the database on every request.
- Admin accounts can only log in at `/admin_login`, and regular users only at `/login`.
- Admins can reset passwords for regular users only, not for other admins.

## Production settings

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Session signing key. If it isn't set, a random key is generated and saved to `instance/secret_key`. |
| `FORCE_HTTPS=1` | Redirects to HTTPS, enables HSTS, and makes cookies HTTPS-only. Turn this on when serving over HTTPS. |
| `RATELIMIT_STORAGE_URI` | For example `redis://localhost:6379`. Use this when running more than one worker process. |

Run behind a real WSGI server (e.g. `waitress-serve --port=8000 app:app` on Windows), not the Flask dev server.

## Tests

```powershell
pip install pytest
pytest -q
```

# Flask User & Admin Accounts

A Flask web app with user sign-up, separate user and admin logins, and an admin
panel for resetting user passwords. Data is stored in a **persistent SQLite
database** at `instance/app.db`.

## Setup

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

## Create an admin account

Admins can't sign up through the website. Create one from the command line
(you'll be asked for the password):

```bash
flask --app app create-admin <username>
```

Running it again for an existing username makes that account an admin and sets its password.

Another option is to set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before the first start. The app
creates that admin only if no admin exists yet.

## Run

```bash
python app.py            # http://127.0.0.1:5000
```

| Page | URL |
|---|---|
| Home | `/` |
| Create account | `/create_user` |
| User login | `/login` → redirects to `/user` |
| Admin login | `/admin_login` → redirects to `/admin` |
| Admin password reset | `/admin/reset_password` (linked from `/admin`) |
| Log out | `POST /logout` (button in the nav bar) |

## Tests

```bash
python -m unittest discover tests
```

The tests use a separate temporary database, so they never touch `instance/app.db`.

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | generated once, saved to `instance/secret_key` | Signs session cookies |
| `DATABASE_URL` | `sqlite:///instance/app.db` | Any SQLAlchemy URL (e.g. PostgreSQL) |
| `USE_HTTPS` | `0` | Set to `1` in production behind TLS: forces HTTPS, HSTS, secure cookies |
| `RATELIMIT_STORAGE_URI` | `memory://` | Use `redis://...` when running multiple workers |
| `FLASK_DEBUG` | `0` | Enable the debugger. Never use it in production |

For production, run under a WSGI server, e.g. `waitress-serve app:app` (Windows) or
`gunicorn app:app` (Linux).

## Security features

- Passwords hashed with **Argon2** (rehashed automatically if parameters change)
- CSRF protection on every form (Flask-WTF)
- Rate limiting on login and sign-up (Flask-Limiter)
- Security headers and Content-Security-Policy (Flask-Talisman)
- The session is cleared on login to prevent session fixation. Cookies are HttpOnly and SameSite=Lax
- Resetting a password logs that user out of all existing sessions
- Admin-only routes return 403 for normal users. The admin login rejects non-admin accounts
- Admin passwords can't be reset from the web panel. Use the CLI instead
- Login timing is the same whether or not the username exists, so it doesn't reveal which usernames exist

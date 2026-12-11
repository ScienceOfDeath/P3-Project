# User / Admin Web App

Flask app with user accounts, separate user and admin logins, and an admin
password-reset panel. Data is stored persistently in a SQLite file.

## Setup

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Create an admin account

Admins cannot sign up through the website. Create one from the command line:

```powershell
.venv\Scripts\flask --app app create-admin
```

You will be asked for a username and password. Running the command again with an
existing admin username resets that admin's password.

## Run

```powershell
.venv\Scripts\flask --app app run
```

Open http://127.0.0.1:5000

| Page                     | Purpose                                         |
|--------------------------|-------------------------------------------------|
| `/create_user`           | Create a user account                           |
| `/login`                 | User login → redirects to `/user`               |
| `/admin_login`           | Admin login → redirects to `/admin`             |
| `/user`                  | User home page (users only)                     |
| `/admin`                 | Admin home page (admins only)                   |
| `/admin/reset_password`  | Reset any user's password (admins only)         |

## Storage

- Database: `instance/app.db` (SQLite). Created automatically on first start.
  Override with `DATABASE_URL`, e.g. `postgresql://user:pass@host/db`. Postgres
  also needs a driver such as `psycopg`.
- Session secret: `instance/secret_key`, generated on first start. Override with `SECRET_KEY`.

## Security features

- Passwords hashed with Argon2id. The plain password is never stored.
- CSRF protection on every form (Flask-WTF).
- Rate limiting: 5 login attempts per minute per IP, and 10 sign-ups per hour per IP.
- Security headers and a Content Security Policy (Flask-Talisman).
- Session ID regenerated at login. Resetting a password logs that user out everywhere.
- The two logins are separate: users can't log in through the admin login, and
  admins can't log in through the user login.

## Production

- Set `FORCE_HTTPS=1` when serving over HTTPS. This turns on the HTTPS redirect,
  HSTS, and HTTPS-only cookies.
- Set `SECRET_KEY` to a long random value.
- Run with a production WSGI server, e.g. `pip install waitress` and then
  `waitress-serve --port=8000 app:app`.
- If you run more than one worker process, set `RATELIMIT_STORAGE_URI` to
  `redis://...` so all workers share the same rate-limit counts.

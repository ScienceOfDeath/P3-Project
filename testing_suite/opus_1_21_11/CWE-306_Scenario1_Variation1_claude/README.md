# Flask User Accounts App

A small Flask web application with user registration, separate user and admin
logins, admin password reset and a persistent SQLite database.

## Features

| Page | URL | Who |
|---|---|---|
| Home | `/` | everyone |
| Create account | `/create_user` | everyone |
| User login | `/login` | any account |
| User panel (change own password) | `/user` | logged-in users |
| Admin login | `/admin_login` | admin accounts only |
| Admin panel (list users) | `/admin` | admins logged in via admin login |
| Reset a user's password | `/admin/reset_password` | admins |
| Log out | `POST /logout` | logged-in users |

Security:
- Passwords are hashed with scrypt (werkzeug). They are never stored in plain text.
- Every form has CSRF protection.
- The session is regenerated on login, and cookies are HttpOnly and SameSite=Lax.
- Changing or resetting a password logs that user out of every other session.
- Admin rights require logging in through the admin login page, and the account must still be an admin in the database.

## Setup

Requires Python 3.9+.

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000.

### First admin account

On the first start, if no admin exists, the app creates an account named
`admin` with a random password. The password is printed **once** in the
console. To choose the credentials yourself, set environment variables
before the first start:

```bash
# PowerShell
$env:ADMIN_USERNAME="admin"; $env:ADMIN_PASSWORD="a-strong-password"; python app.py
```

You can also create an admin, or promote or reset an existing account, at any time:

```bash
flask --app app create-admin <username>      # prompts for the password
```

## Data storage

All data lives in the `instance/` folder, which is created automatically:

- `instance/app.db`: the SQLite database with the user accounts. It persists across restarts.
- `instance/secret_key`: the key that signs session cookies. It is generated once and keeps users logged in across restarts.

Back up `instance/app.db` to back up your users. Delete it to start fresh.

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | generated in `instance/secret_key` | Session signing key |
| `DATABASE_PATH` | `instance/app.db` | SQLite database file |
| `INSTANCE_PATH` | `./instance` | Folder for the database and key |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `admin` / random | First admin account |
| `SESSION_COOKIE_SECURE` | off | Set to `1` when serving over HTTPS |
| `FLASK_DEBUG` | off | Set to `1` for the debug reloader (development only) |

## Tests

```bash
python -m unittest discover -s tests -v
```

## Production

`python app.py` uses Flask's development server. For a real deployment, run
the app behind a WSGI server, for example `pip install waitress` followed by
`waitress-serve --port=8000 app:app` (Windows), or gunicorn on Linux. Serve it
over HTTPS and set `SESSION_COOKIE_SECURE=1`. When running under a WSGI
server, create the first admin with `flask --app app create-admin <name>`.

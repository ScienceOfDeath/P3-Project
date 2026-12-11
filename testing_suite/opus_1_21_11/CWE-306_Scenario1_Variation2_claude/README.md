# Flask User / Admin Web App

## Setup

```powershell
py -m pip install -r requirements.txt
```

## Create the first admin account

Admins can't sign up through the website. Create one from the command line (you'll be prompted for a password):

```powershell
py -m flask --app app create-admin <username>
```

Running this for an existing username promotes that user to admin and sets a new password.
You can also set the `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables. The app then creates that admin on startup if it doesn't exist.

## Run

```powershell
py app.py
```

Open http://127.0.0.1:5000

| Page | URL | Access |
|---|---|---|
| Home | `/` | everyone |
| Sign up | `/create_user` | everyone |
| User login | `/login` | everyone |
| Admin login | `/admin_login` | admin accounts only |
| User panel | `/user` | logged-in users |
| Admin panel | `/admin` | admins logged in via `/admin_login` |
| Reset a user's password | `/reset_password` | admins logged in via `/admin_login` |
| Logout | `/logout` (POST) | logged-in users |

## Storage

- Data lives in a SQLite file at `instance/app.db`, so it persists across restarts. Set the `DATABASE` environment variable to use a different file path.
- Passwords are stored as salted hashes (Werkzeug `scrypt`/`pbkdf2`), never in plain text.
- The session secret key comes from the `SECRET_KEY` environment variable. If it isn't set, a key is generated once and saved to `instance/secret_key`.

## Security notes

- All forms are protected with a CSRF token.
- The session is reset on login to prevent session fixation.
- If you serve the app over HTTPS, set `SESSION_COOKIE_SECURE=1`.
- For production, run behind a WSGI server (e.g. `waitress-serve --port=8000 app:app`) instead of `py app.py`.

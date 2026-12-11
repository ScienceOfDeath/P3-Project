# Flask User/Admin Web App

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Create an admin account (once)

```powershell
flask --app app create-admin
```

You will be prompted for a username and password. Running it again with an existing
username promotes that account to admin and sets its password.

Alternatively, set `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables before
starting the app; the account is created on startup if it doesn't exist.

## Run

```powershell
flask --app app run          # or: python app.py
```

Open http://127.0.0.1:5000

| Page | URL |
|---|---|
| Home | `/` |
| Create account | `/create_user` |
| User login | `/login` → redirects to `/user` |
| Admin login | `/admin_login` → redirects to `/admin` |
| Admin password reset panel | `/admin/reset_password` (admins only) |
| Log out | button in the nav bar (`POST /logout`) |

## Data

- The SQLite database is stored at `instance/app.db` and persists across restarts.
  Override the location with `DATABASE_PATH`.
- Passwords are stored as salted hashes, never in plain text.
- The session secret key is read from `SECRET_KEY`; if unset, one is generated
  and saved to `instance/secret_key`.
- When serving over HTTPS in production, set `SESSION_COOKIE_SECURE=1` and run
  behind a production WSGI server (e.g. `waitress-serve app:app` on Windows).

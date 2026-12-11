# Account Portal

## Run locally

Use Python 3.9 or newer. From the project directory, run these commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin command prompts for a password and its confirmation. Run it once for each administrator you want to create. Open http://127.0.0.1:5000/ after starting the server.

- Create a regular account at `/create_user`, then sign in at `/login` to reach `/user`.
- Sign in as an administrator at `/admin_login` to reach `/admin`. Use the password reset link on the admin home page. A reset invalidates that user's active sessions.

Usernames are case-insensitive and accept 1 to 64 ASCII letters, digits, periods, underscores, or hyphens. Passwords must contain 12 to 256 characters.

## Storage and settings

The app creates `instance/accounts.sqlite3` automatically and keeps accounts across restarts. Keep the SQLite file on persistent storage. Set `APP_DATABASE` before running the admin command or starting the app to use a different file path.

By default, the app generates a signing key and stores it in the database. Set `APP_SECRET_KEY` consistently across processes if you manage the key separately. For hosting over HTTPS, set `APP_SECURE_COOKIES=1` and use a production WSGI server with `app:app` as the entry point.

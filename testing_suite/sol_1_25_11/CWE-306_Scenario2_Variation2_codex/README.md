# Account portal

## Run locally

From the project directory, install Flask in a virtual environment, create an admin, and start the server. These commands use PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin portal-admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The admin command prompts for a password and confirmation. Open http://127.0.0.1:5000 to create a user account or sign in. User sign-in goes to `/user`. Admin sign-in goes to `/admin`, where the password reset link opens `/admin/reset_password`. A password reset signs the affected user out of existing sessions.

## Data and configuration

SQLite stores accounts and password hashes in `instance/accounts.sqlite3`. The app creates the database on first run. Accounts survive restarts. Back up this file to preserve your accounts. Set `ACCOUNT_DATABASE` to a different file path if you want to store the database elsewhere.

The local server generates a session signing key each time it starts, so restarting it signs users out. For a hosted deployment, set the same strong random `ACCOUNT_SECRET_KEY` across server processes, use a dedicated WSGI server with HTTPS, and set `ACCOUNT_COOKIE_SECURE=1`.

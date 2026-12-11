# Account portal

Requires Python 3.10 or later. SQLite ships with Python.

## Run locally

From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin operator
.\.venv\Scripts\python.exe -m flask --app app run
```

Open `http://127.0.0.1:5000`. The admin setup command prompts for a password and its confirmation. Replace `operator` with the username you want. New and reset passwords must contain 12 to 128 characters.

Users can register at `/create_user` and sign in at `/login` to reach `/user`. Admins sign in at `/admin_login` to reach `/admin`, which links to the password reset panel. Resetting a user's password ends their active sessions.

The app creates `instance/accounts.sqlite3` on first startup. Keep this file to retain accounts across restarts. You can set `APP_DATABASE` to an absolute path on persistent storage before running the app or its admin setup command.

## Run with Waitress

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 app:app
```

For an HTTPS deployment, put Waitress behind an HTTPS reverse proxy that preserves the public `Host` header. Set `APP_SECURE_COOKIES=1` and add `--url-scheme=https` to the Waitress command. The app persists a generated session signing key in SQLite by default. Set `APP_SECRET_KEY` to a stable deployment secret if you manage keys separately.
